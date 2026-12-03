// Executes the actual sketch with fake time, serial and pins; no device access.
#include "Arduino.h"
#include <cassert>
#include <cmath>
#include <iostream>
#include <algorithm>

unsigned long fakeUs = 0;
int pins[32] = {};
std::vector<unsigned long> aPulses, bPulses;
FakeSerial Serial;
#include "../../firmware/Ripple_Velocity/Ripple_Velocity.ino"

void command(const std::string &text) {
  Serial.incoming += text + "\n";
  while (Serial.available()) loop();
}
void advance(unsigned long us) {
  unsigned long end = fakeUs + us;
  while (fakeUs < end) { fakeUs += 1; loop(); }
}
void reference(float x = 0, float y = 0) {
  command("RESET");
  command("INIT " + std::to_string(x) + " " + std::to_string(y));
  assert(initialized);
  command("H"); advance(600000);
  aPulses.clear(); bPulses.clear(); Serial.outgoing.clear();
}
void stream(float vx, float vy, int durationMs) {
  for (int ms = 0; ms < durationMs; ms += 100) {
    command("V " + std::to_string(vx) + " " + std::to_string(vy));
    advance(100000);
  }
}

int main() {
  setup();
  assert(Serial.baud == 9600 && motor.pin == 9 && motor.angle == 180);
  assert(!initialized && servoClosed && !moving());
  command("H"); advance(600000); command("V 3 0"); advance(100000);
  assert(!moving() && aPosition == 0 && bPosition == 0);
  reference();
  stream(5, 0, 2000);
  assert(std::abs(positionX(aPosition, bPosition) - 10) < 0.03);
  assert(std::abs(positionY(aPosition, bPosition)) < 0.0001);
  assert(aPulses.size() >= 795 && bPulses.size() >= 795);
  for (size_t i = 1; i < aPulses.size(); ++i) {
    // Same-rate heartbeats do not introduce stop/start gaps or catch-up bursts.
    assert(aPulses[i] - aPulses[i - 1] == 2500);
  }
  command("V 0 0"); long a = aPosition, b = bPosition;
  advance(100000); assert(a == aPosition && b == bPosition);
  reference(); stream(0, 3, 1000);
  assert(std::abs(positionX(aPosition, bPosition)) < 0.0001);
  assert(std::abs(positionY(aPosition, bPosition) - 3) < 0.03);
  assert(aPosition > 0 && bPosition < 0);
  reference(); stream(5, 5, 1000);
  assert(aPulses.size() >= 795 && aPulses.size() <= 800 && bPulses.empty());
  assert(std::abs(positionX(aPosition, bPosition) - 5) < 0.03);
  assert(std::abs(positionY(aPosition, bPosition) - 5) < 0.03);
  command("S"); a = aPosition; advance(200000); assert(a == aPosition);
  reference(100, 100); stream(-3, -1, 1000);
  assert(std::abs(positionX(aPosition, bPosition) - 97) < 0.03);
  assert(std::abs(positionY(aPosition, bPosition) - 99) < 0.03);
  // Servo actions are independent of both velocity and axis timing.
  command("L"); a = aPosition; advance(100000); assert(a != aPosition && moving() && servoClosed);
  command("H"); command("V 3 0"); assert(moving());
  reference(); command("V 3 0"); advance(450000);
  assert(!moving()); assert(Serial.outgoing.find("EVENT WATCHDOG") != std::string::npos);
  // Outbound movement from any workspace edge cannot issue an outside step.
  reference(); stream(-5, 0, 100);
  assert(aPosition == 0 && bPosition == 0 && !moving());
  reference(); stream(0, -5, 100);
  assert(aPosition == 0 && bPosition == 0 && !moving());
  reference(1500, 1500); stream(5, 5, 100);
  assert(aPosition == 0 && bPosition == 0 && !moving());
  reference(); command("INIT 20 20"); // reference may be set with the tool open
  assert(referenceX == 20 && referenceY == 20);
  stream(3,0,100); command("INIT 30 30"); // axes must still be stopped first
  assert(referenceX == 20 && referenceY == 20);
  command("V nan 0"); assert(!moving());
  command("V 1 2 trailing"); assert(!moving());
  command(std::string(140, '9')); assert(!moving() && !inputOverflow);
  command("RESET"); assert(!initialized && servoClosed && !moving());
  command("INIT -1 0"); assert(initialized);
  command("RESET");
  command("INIT 0 0 extra"); assert(!initialized);
  reference(100, 100); stream(40, 0, 1000);
  assert(positionX(aPosition, bPosition) > 139.8); // actual speed above old 5-mm/s cap
  for (size_t i = 1; i < aPulses.size(); ++i) assert(aPulses[i] - aPulses[i - 1] >= MIN_STEP_INTERVAL_US);
  reference(100, 100);
  for (int repeat = 0; repeat < 10; ++repeat) {
    const float vectors[4][2] = {{3,0},{0,3},{-3,0},{0,-3}};
    for (const auto &v : vectors) {
      float beforeX = positionX(aPosition,bPosition), beforeY = positionY(aPosition,bPosition);
      stream(v[0],v[1],100);
      float dx = positionX(aPosition,bPosition)-beforeX, dy = positionY(aPosition,bPosition)-beforeY;
      if (v[0]) { assert(dx * v[0] > 0); assert(fabs(dy)<0.02); }
      if (v[1]) { assert(dy * v[1] > 0); assert(fabs(dx)<0.02); }
    }
  }
  reference(); stream(-3,0,100);
  assert(blockedAxes == 1 && !moving() && initialized && !servoClosed);
  stream(3,0,100); assert(positionX(aPosition,bPosition)>0.2 && blockedAxes==0);
  reference(); stream(-3,3,100); // X blocked, Y still moves
  assert(blockedAxes==1 && positionY(aPosition,bPosition)>0.2);
  reference(); command("LIMITS OFF 1000"); stream(-5,0,200);
  assert(!limitsEnabled && positionX(aPosition,bPosition)<-0.9);
  advance(1100000); assert(limitsEnabled && !moving());
  float outsideX=positionX(aPosition,bPosition);
  stream(3,0,100); assert(positionX(aPosition,bPosition)>outsideX+0.2); // recovery from outside
  command("BOUNDS -10 10 -20 20");
  assert(minX==-10 && maxX==10 && minY==-20 && maxY==20);
  command("LIMITS OFF 300000"); command("RESET"); assert(limitsEnabled && !overrideActive);
  command("BOUNDS 0 1500 0 1500");
  command("MAP 1 0 0 0"); assert(!initialized);
  reference(100,100); stream(3,0,100); assert(aPosition>0 && bPosition==0);
  float cartX=positionX(aPosition,bPosition); stream(0,3,100);
  assert(positionY(aPosition,bPosition)>100.2 && fabs(positionX(aPosition,bPosition)-cartX)<0.001);
  command("MAP 1 1 1 0"); assert(!initialized);
  reference(100,100); stream(3,0,100);
  assert(aPosition==0 && bPosition<0 && positionX(aPosition,bPosition)>100.2);
  command("MAP 0 0 0 0"); command("BOUNDS 0 1500 0 1500");
  // Stops invalidate the cached velocity; a servo close preserves axis motion.
  reference(100,100); stream(5,0,200);
  command("S"); a=aPosition; advance(30000); assert(aPosition==a);
  stream(5,0,100); assert(aPosition>a+30);
  command("L"); a=aPosition; Serial.outgoing.clear();
  command("V 5.000000 0.000000"); advance(100000);
  assert(aPosition>a+30 && moving() && servoClosed);
  assert(Serial.outgoing.find("ERR")==std::string::npos);
  command("S"); a=aPosition; advance(100000); assert(aPosition==a && !moving());
  std::cout << "Firmware checks passed: continuous pulses, CoreXY axes, speed ceiling, stop, watchdog, bounds, reference, parser.\n";
}
