// Execute the restored velocity sketch with fake serial, time and GPIO.
#include "Arduino.h"
#include <iostream>
#include <string>
unsigned long fakeUs = 0;
int pins[32] = {};
std::vector<unsigned long> aPulses, bPulses;
FakeSerial Serial;
#include "../../firmware/Ripple_Velocity/Ripple_Velocity.ino"
int main() {
  setup();
  std::string line;
  while (std::getline(std::cin, line)) {
    if (line.rfind("C ", 0) == 0) {
      Serial.incoming += line.substr(2) + "\n";
      while (Serial.available()) loop();
    } else if (line.rfind("A ", 0) == 0) {
      unsigned long end = fakeUs + std::stoul(line.substr(2));
      while (fakeUs < end) { fakeUs += 10; loop(); }
    } else if (line == "D") {
      std::cout << "DIAG " << positionX(aPosition, bPosition) << ' ' << positionY(aPosition, bPosition)
                << ' ' << aPosition << ' ' << bPosition << ' ' << motor.angle
                << ' ' << rateA << ' ' << rateB << ' ' << phaseA << ' ' << phaseB
                << ' ' << aPulses.size() << ' ' << bPulses.size() << ' ' << Serial.baud
                << ' ' << initialized << ' ' << moving() << ' ' << !servoClosed << "\n";
    }
    std::cout << Serial.outgoing;
    Serial.outgoing.clear();
    std::cout << "@END\n" << std::flush;
  }
}
