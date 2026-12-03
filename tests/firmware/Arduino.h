#pragma once
#include <cstdint>
#include <iomanip>
#include <sstream>
#include <string>
#include <vector>

using byte = unsigned char;
const int LOW = 0, HIGH = 1, OUTPUT = 1;
extern unsigned long fakeUs;
extern int pins[32];
extern std::vector<unsigned long> aPulses, bPulses;
inline unsigned long micros() { return fakeUs; }
inline unsigned long millis() { return fakeUs / 1000; }
inline void delayMicroseconds(unsigned int) {}
inline void pinMode(byte, int) {}
inline void digitalWrite(byte pin, int value) {
  if (value == LOW && pins[pin] == HIGH) {
    if (pin == 2) aPulses.push_back(fakeUs);
    if (pin == 3) bPulses.push_back(fakeUs);
  }
  pins[pin] = value;
}

class FakeSerial {
 public:
  std::string incoming, outgoing;
  int baud = 0;
  void begin(int value) { baud = value; }
  int available() { return static_cast<int>(incoming.size()); }
  int availableForWrite() { return 64; }
  char read() { char c = incoming.front(); incoming.erase(0, 1); return c; }
  template<class T> void print(const T &value) { std::ostringstream stream; stream << value; outgoing += stream.str(); }
  void print(float value, int precision) { std::ostringstream stream; stream << std::fixed << std::setprecision(precision) << value; outgoing += stream.str(); }
  template<class T> void println(const T &value) { print(value); outgoing += '\n'; }
  void println(float value, int precision) { print(value, precision); outgoing += '\n'; }
};
extern FakeSerial Serial;
