// Actual point-target sketch with synthetic time/serial/GPIO; no devices.
#include "Arduino.h"
#include <cassert>
#include <cmath>
#include <iostream>
#include <string>

unsigned long fakeUs = 0;
int pins[32] = {};
std::vector<unsigned long> aPulses, bPulses;
FakeSerial Serial;
#include "../../firmware/Ripple_Velocity/Ripple_Velocity.ino"

void command(const std::string &text) {
  Serial.incoming += text + "\n";
  while (Serial.available()) loop();
}

void advance(unsigned long us, bool enforceBounds = false) {
  unsigned long end = fakeUs + us;
  while (fakeUs < end) {
    long previousA = aPosition, previousB = bPosition;
    ++fakeUs; loop();
    if (enforceBounds && (previousA != aPosition || previousB != bPosition)) {
      long x, y;
      motorPositionTicks(aPosition, bPosition, x, y);
      assert(x >= pointMinX && x <= pointMaxX);
      assert(y >= pointMinY && y <= pointMaxY);
    }
  }
}

void reference(float x, float y, const std::string &bounds = "-100 100 -100 100",
               const std::string &mapping = "0 0 0 0") {
  command("S"); command("MAP " + mapping); command("BOUNDS " + bounds);
  command("RESET");
  command("INIT " + std::to_string(x) + " " + std::to_string(y));
  assert(initialized && !pointActive && !moving());
  aPulses.clear(); bPulses.clear(); Serial.outgoing.clear();
}

void finishPoint(float x, float y, float speed, bool enforceBounds = true) {
  const std::string text = "P " + std::to_string(x) + " " + std::to_string(y) + " " + std::to_string(speed);
  command(text);
  for (int i = 0; moving() && i < 300; ++i) {
    advance(100000, enforceBounds);
    if (moving()) command(text);
  }
  assert(!moving() && !pointActive);
  if (Serial.outgoing.find("ERR") != std::string::npos) {
    std::cerr << "Target " << text << " from reference " << referenceX << "," << referenceY
              << " mapping " << (int)driveMode << swapAxes << invertX << invertY << "\n" << Serial.outgoing;
  }
  assert(Serial.outgoing.find("ERR") == std::string::npos);
  assert(std::abs(positionX(aPosition, bPosition) - x) <= 0.0126);
  assert(std::abs(positionY(aPosition, bPosition) - y) <= 0.0126);
}

int main() {
  setup();
  assert(Serial.outgoing.find("READY 4 ") != std::string::npos);
  assert(Serial.outgoing.find("CAPS GRID_TARGET\n") != std::string::npos);
  command("P 1 1 5"); assert(!moving() && !initialized);
  assert(Serial.outgoing.find("ERR NOT_INITIALIZED") != std::string::npos);

  // Endpoint counter guards land exactly, including flowers at both bounds.
  reference(0, 0, "0 10 0 10");
  finishPoint(10, 10, 40);
  assert(positionX(aPosition, bPosition) == 10 && positionY(aPosition, bPosition) == 10);
  finishPoint(0, 10, 40);
  finishPoint(0, 0, 40);
  assert(aPosition == 0 && bPosition == 0);
  long stoppedA = aPosition, stoppedB = bPosition;
  advance(500000, true);
  assert(aPosition == stoppedA && bPosition == stoppedB);

  // Repeated targets preserve pulse spacing while refreshing the watchdog.
  reference(0, 0, "0 30 0 30");
  finishPoint(20, 0, 5);
  assert(aPulses.size() == 1600 && bPulses.size() == 1600);
  for (size_t i = 1; i < aPulses.size(); ++i) assert(aPulses[i] - aPulses[i - 1] == 2500);

  // Logical point coordinates survive every selectable layout/transform.
  for (int mode = 0; mode <= 1; ++mode) {
    for (int swap = 0; swap <= 1; ++swap) {
      for (int ix = 0; ix <= 1; ++ix) {
        for (int iy = 0; iy <= 1; ++iy) {
          std::string map = std::to_string(mode) + " " + std::to_string(swap) + " " + std::to_string(ix) + " " + std::to_string(iy);
          reference(0.5, 0.5, "0 10 0 10", map);
          finishPoint(4, 3, 20);
          finishPoint(0, 0, 20);
          reference(0.003, 0.007, "0 10 0 10", map);
          finishPoint(10, 0, 40);
          finishPoint(10, 10, 40);
          finishPoint(0, 10, 40);
          finishPoint(0, 0, 40);
        }
      }
    }
  }

  // Negative staging positions need no grid/initialization bounds bypass.
  reference(-5, -7, "-10 10 -10 10");
  finishPoint(0, 0, 20);
  // Even an already-outside reference may recover monotonically inward.
  reference(-5, -7, "0 10 0 10");
  finishPoint(0, 0, 20, false);
  assert(positionX(aPosition, bPosition) == 0 && positionY(aPosition, bPosition) == 0);

  // An arbitrary reference is rounded to a neighbouring in-bounds lattice point.
  reference(-0.003, -0.003, "0 1 0 1");
  finishPoint(0, 0, 1, false);
  assert(positionX(aPosition, bPosition) >= 0 && positionY(aPosition, bPosition) >= 0);
  reference(0.003, 0.003, "0 0.001 0 0.001");
  command("P 0 0 1"); assert(!moving());
  assert(Serial.outgoing.find("ERR TARGET_UNREACHABLE") != std::string::npos);

  // Endpoint limits are rejected before travel, rather than clipped off-grid.
  reference(1, 1, "0 10 0 10");
  command("P 11 2 5"); assert(!moving() && aPosition == 0 && bPosition == 0);
  assert(Serial.outgoing.find("ERR TARGET_BOUNDS") != std::string::npos);
  for (const auto &invalid : {"P 1 1 0", "P 1 1 -1", "P nan 1 2", "P 1 2 3 trailing"}) {
    command(invalid); assert(!moving() && !pointActive);
  }

  // H/L never cancel target movement or demand a servo-settling pause.
  reference(1, 1, "0 20 0 20");
  command("P 10 1 5"); assert(pointActive && servoClosed);
  advance(100000, true); long before = aPosition;
  command("H"); advance(100000, true);
  assert(pointActive && !servoClosed && aPosition > before);
  before = aPosition;
  command("L"); command("P 10 1 5"); advance(100000, true);
  assert(pointActive && servoClosed && aPosition > before);
  command("S"); stoppedA = aPosition; advance(500000, true);
  assert(!pointActive && !moving() && aPosition == stoppedA);

  // Watchdog, configuration, reference and free velocity cancel finite moves.
  reference(1, 1, "0 20 0 20");
  command("P 10 1 5"); advance(450000, true);
  assert(!pointActive && !moving());
  assert(Serial.outgoing.find("EVENT WATCHDOG") != std::string::npos);
  for (const auto &cancel : {"BOUNDS 0 20 0 20", "MAP 0 0 0 0", "LIMITS OFF 1000", "LIMITS ON", "RESET"}) {
    reference(1, 1, "0 20 0 20");
    command("P 10 1 5"); advance(10000, true);
    command(cancel); assert(!pointActive && !moving());
  }
  reference(1, 1, "0 20 0 20");
  command("P 10 1 5"); advance(10000, true);
  command("INIT 2 2"); assert(!pointActive && !moving() && referenceX == 1);
  command("P 10 1 5"); advance(10000, true);
  command("V -5 0"); assert(!pointActive && moving());
  before = aPosition; advance(50000, true); assert(aPosition < before);
  command("V 0 0"); assert(!pointActive && !moving());

  // Explicit limit overrides use the same state in both movement modes.
  reference(1, 1, "0 2 0 2");
  command("LIMITS OFF 1000");
  command("P -5 1 5"); assert(pointActive && moving());
  for (int i = 0; i < 9; ++i) { advance(100000); command("P -5 1 5"); }
  advance(150000);
  assert(limitsEnabled && !pointActive && !moving());

  // A new point can reverse or replace an unfinished point; no stale endpoint.
  reference(5, 5, "0 10 0 10");
  command("P 10 10 5"); advance(100000, true);
  finishPoint(0, 0, 20);
  assert(positionX(aPosition, bPosition) == 0 && positionY(aPosition, bPosition) == 0);
  std::cout << "Grid firmware checks passed: bounded endpoints, transforms, staging, quantization, heartbeat, servo, stops, watchdog.\n";
}
