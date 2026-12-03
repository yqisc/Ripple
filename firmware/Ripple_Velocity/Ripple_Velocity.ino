#include <Servo.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

// Existing pins, servo angles, baud rate and steps/mm are unchanged.
Servo motor;
const byte SERVO_PIN = 9;
const int CLOSE_PULSE = 180, OPEN_PULSE = 20;
const byte A_PUL = 2, B_PUL = 3, A_DIR = 5, B_DIR = 6;
const bool INVERT_A = false, INVERT_B = false;
const float STEPS_PER_MM = 80.0;
const unsigned int PULSE_WIDTH_US = 20, DIRECTION_SETUP_US = 20;
// Electrical timing guard, not a measured motor speed rating. No 2500-us cap.
const unsigned long MIN_STEP_INTERVAL_US = PULSE_WIDTH_US + DIRECTION_SETUP_US;
const float MAX_MOTOR_RATE = 1000000.0 / MIN_STEP_INTERVAL_US;
const float POSITION_GUARD_MM = 1000000.0;
const unsigned long WATCHDOG_MS = 400, STATE_INTERVAL_MS = 200;

bool initialized = false, servoClosed = true;
bool limitsEnabled = true, overrideActive = false;
unsigned long overrideStartedMs = 0, overrideDurationMs = 0;
float minX = 0, maxX = 1500, minY = 0, maxY = 1500;
// 0 = CoreXY, 1 = independent Cartesian X/Y motors.
byte driveMode = 0;
bool swapAxes = false, invertX = false, invertY = false;
byte blockedAxes = 0; // X-min=1, X-max=2, Y-min=4, Y-max=8
long aPosition = 0, bPosition = 0;
float referenceX = 0, referenceY = 0;
float requestedX = 0, requestedY = 0, plannedX = 0, plannedY = 0;
float rateA = 0, rateB = 0, peakRate = 0;
// Ratios are calculated only when a command/limit changes. Integer stepping
// keeps floating-point division and coordinate conversion out of the pulse loop.
const long PHASE_ONE = 1L << 24;
long phaseA = 0, phaseB = 0, incrementA = 0, incrementB = 0;
long edgeMinX = 0, edgeMaxX = 0, edgeMinY = 0, edgeMaxY = 0;
long guardMinX = 0, guardMaxX = 0, guardMinY = 0, guardMaxY = 0;
int requestedDirX = 0, requestedDirY = 0;
unsigned long tickIntervalUs = MIN_STEP_INTERVAL_US;
unsigned long lastVelocityMs = 0, lastTickUs = 0, lastStateMs = 0, lastLimitsMs = 0;
char input[112];
char lastVelocityText[56] = "";
byte inputLength = 0;
bool inputOverflow = false;

void logicalToMotors(float x, float y, float &a, float &b) {
  if (invertX) x = -x;
  if (invertY) y = -y;
  if (swapAxes) { float t = x; x = y; y = t; }
  a = driveMode == 0 ? x + y : x;
  b = driveMode == 0 ? x - y : y;
}
void motorPosition(long a, long b, float &x, float &y) {
  float mx = a / STEPS_PER_MM, my = b / STEPS_PER_MM;
  x = driveMode == 0 ? (mx + my) * 0.5 : mx;
  y = driveMode == 0 ? (mx - my) * 0.5 : my;
  if (swapAxes) { float t = x; x = y; y = t; }
  if (invertX) x = -x;
  if (invertY) y = -y;
  x += referenceX; y += referenceY;
}
float positionX(long a, long b) { float x, y; motorPosition(a, b, x, y); return x; }
float positionY(long a, long b) { float x, y; motorPosition(a, b, x, y); return y; }
// Relative logical coordinates in half-step units; references are accounted
// for by the cached bounds. Validated coordinates stay well within long range.
void motorPositionTicks(long a, long b, long &x, long &y) {
  x = driveMode == 0 ? a + b : 2 * a;
  y = driveMode == 0 ? a - b : 2 * b;
  if (swapAxes) { long t = x; x = y; y = t; }
  if (invertX) x = -x;
  if (invertY) y = -y;
}
void refreshCoordinateLimits() {
  const float scale = 2 * STEPS_PER_MM;
  edgeMinX = (long)floor((minX - referenceX) * scale + 2);
  edgeMaxX = (long)ceil((maxX - referenceX) * scale - 2);
  edgeMinY = (long)floor((minY - referenceY) * scale + 2);
  edgeMaxY = (long)ceil((maxY - referenceY) * scale - 2);
  guardMinX = (long)ceil((-POSITION_GUARD_MM - referenceX) * scale);
  guardMaxX = (long)floor((POSITION_GUARD_MM - referenceX) * scale);
  guardMinY = (long)ceil((-POSITION_GUARD_MM - referenceY) * scale);
  guardMaxY = (long)floor((POSITION_GUARD_MM - referenceY) * scale);
}
byte blockedAt(long x, long y) {
  if (!limitsEnabled) return 0;
  byte mask = 0;
  if (requestedDirX < 0 && x <= edgeMinX) mask |= 1;
  if (requestedDirX > 0 && x >= edgeMaxX) mask |= 2;
  if (requestedDirY < 0 && y <= edgeMinY) mask |= 4;
  if (requestedDirY > 0 && y >= edgeMaxY) mask |= 8;
  return mask;
}
bool moving() { return rateA != 0 || rateB != 0; }
int direction(float value) { return value > 0 ? 1 : (value < 0 ? -1 : 0); }

void stopMotion() {
  requestedX = requestedY = plannedX = plannedY = 0;
  rateA = rateB = peakRate = phaseA = phaseB = 0;
  incrementA = incrementB = 0;
  requestedDirX = requestedDirY = 0;
  blockedAxes = 0;
  lastVelocityText[0] = '\0';
  digitalWrite(A_PUL, HIGH); digitalWrite(B_PUL, HIGH);
}
void reportLimits() {
  unsigned long elapsed = millis() - overrideStartedMs;
  unsigned long remaining = overrideActive && elapsed < overrideDurationMs ? overrideDurationMs - elapsed : 0;
  Serial.print("LIMITS "); Serial.print(limitsEnabled ? 1 : 0);
  Serial.print(' '); Serial.println(remaining);
  lastLimitsMs = millis();
}
void reportBounds() {
  Serial.print("BOUNDS "); Serial.print(minX, 3); Serial.print(' '); Serial.print(maxX, 3);
  Serial.print(' '); Serial.print(minY, 3); Serial.print(' '); Serial.println(maxY, 3);
}
void reportMapping() {
  Serial.print("MAP "); Serial.print((int)driveMode); Serial.print(' '); Serial.print(swapAxes ? 1 : 0);
  Serial.print(' '); Serial.print(invertX ? 1 : 0); Serial.print(' '); Serial.println(invertY ? 1 : 0);
}
void reportReady() {
  Serial.print("READY 4 "); Serial.print(STEPS_PER_MM, 4);
  Serial.print(' '); Serial.print(MAX_MOTOR_RATE, 1);
  Serial.print(' '); Serial.print(maxX - minX, 3); Serial.print(' '); Serial.println(maxY - minY, 3);
}
void reportState() {
  Serial.print("STATE "); Serial.print(initialized ? 1 : 0);
  Serial.print(' '); Serial.print(servoClosed ? 0 : 1);
  Serial.print(' '); Serial.print(positionX(aPosition, bPosition), 3);
  Serial.print(' '); Serial.print(positionY(aPosition, bPosition), 3);
  Serial.print(' '); Serial.print(moving() ? 1 : 0);
  Serial.print(' '); Serial.println((int)blockedAxes);
  lastStateMs = millis();
}
bool parseNumbers(char *text, float *values, byte count) {
  char *cursor = text, *end;
  for (byte i = 0; i < count; ++i) {
    if (i && *cursor != ' ' && *cursor != '\t') return false;
    double value = strtod(cursor, &end);
    if (end == cursor || !isfinite(value) || fabs(value) > POSITION_GUARD_MM) return false;
    values[i] = value; cursor = end;
  }
  while (*cursor == ' ' || *cursor == '\t') ++cursor;
  return *cursor == '\0';
}

void planVelocity() {
  float vx = requestedX, vy = requestedY;
  long x, y;
  motorPositionTicks(aPosition, bPosition, x, y);
  requestedDirX = direction(requestedX); requestedDirY = direction(requestedY);
  blockedAxes = blockedAt(x, y);
  // A one-step lookahead prevents overshooting without latching a global stop.
  // An already-outside payload may always move toward the configured rectangle.
  if (blockedAxes & 3) vx = 0;
  if (blockedAxes & 12) vy = 0;
  bool restart = !moving() || direction(vx) != direction(plannedX) || direction(vy) != direction(plannedY);
  float nextA, nextB;
  logicalToMotors(vx, vy, nextA, nextB);
  nextA *= STEPS_PER_MM; nextB *= STEPS_PER_MM;
  restart = restart || direction(nextA) != direction(rateA) || direction(nextB) != direction(rateB);
  float peak = fmax(fabs(nextA), fabs(nextB));
  if (peak > MAX_MOTOR_RATE) { nextA *= MAX_MOTOR_RATE / peak; nextB *= MAX_MOTOR_RATE / peak; peak = MAX_MOTOR_RATE; }
  if (restart) {
    phaseA = phaseB = 0;
    lastTickUs = micros();
  }
  digitalWrite(A_DIR, (nextA >= 0) ^ INVERT_A);
  digitalWrite(B_DIR, (nextB >= 0) ^ INVERT_B);
  plannedX = vx; plannedY = vy;
  rateA = nextA; rateB = nextB; peakRate = peak;
  if (peak > 0) {
    tickIntervalUs = (unsigned long)ceil(1000000.0 / peak);
    incrementA = lround(nextA / peak * PHASE_ONE);
    incrementB = lround(nextB / peak * PHASE_ONE);
  } else {
    incrementA = incrementB = 0;
  }
}

void processCommand(char *text) {
  float values[4];
  if (!strcmp(text, "S")) {
    stopMotion(); reportState();
  } else if (!strcmp(text, "L")) {
    servoClosed = true; motor.write(CLOSE_PULSE); reportState();
  } else if (!strcmp(text, "RESET")) {
    stopMotion(); servoClosed = true; motor.write(CLOSE_PULSE);
    initialized = false; overrideActive = false; limitsEnabled = true; reportLimits();
    reportState();
  } else if (!strcmp(text, "?")) {
    reportReady(); reportState(); reportBounds(); reportMapping(); reportLimits();
  } else if (!strcmp(text, "H")) {
    servoClosed = false; motor.write(OPEN_PULSE); reportState();
  } else if (!strncmp(text, "BOUNDS ", 7)) {
    stopMotion();
    if (!parseNumbers(text + 7, values, 4) || values[0] >= values[1] || values[2] >= values[3]) {
      Serial.println("ERR BOUNDS"); return;
    }
    minX = values[0]; maxX = values[1]; minY = values[2]; maxY = values[3];
    refreshCoordinateLimits();
    Serial.println("OK BOUNDS"); reportBounds();
  } else if (!strncmp(text, "MAP ", 4)) {
    stopMotion();
    if (!parseNumbers(text + 4, values, 4)) { Serial.println("ERR MAP"); return; }
    for (byte i = 0; i < 4; ++i) {
      if (values[i] != 0 && values[i] != 1) { Serial.println("ERR MAP"); return; }
    }
    bool changed = driveMode != values[0] || swapAxes != (bool)values[1] || invertX != (bool)values[2] || invertY != (bool)values[3];
    driveMode = (byte)values[0]; swapAxes = values[1]; invertX = values[2]; invertY = values[3];
    if (changed) { initialized = false; referenceX = referenceY = 0; aPosition = bPosition = 0; }
    refreshCoordinateLimits();
    Serial.println("OK MAP"); reportMapping(); reportState();
  } else if (!strcmp(text, "LIMITS ON")) {
    stopMotion(); limitsEnabled = true; overrideActive = false; reportLimits(); reportState();
  } else if (!strncmp(text, "LIMITS OFF ", 11)) {
    stopMotion();
    if (!parseNumbers(text + 11, values, 1) || values[0] < 1000 || values[0] > 600000) {
      Serial.println("ERR OVERRIDE_DURATION"); return;
    }
    limitsEnabled = false; overrideActive = true;
    overrideStartedMs = millis(); overrideDurationMs = (unsigned long)values[0]; reportLimits(); reportState();
  } else if (!strncmp(text, "INIT ", 5)) {
    if (moving()) { Serial.println("ERR STOP_BEFORE_INIT"); return; }
    if (!parseNumbers(text + 5, values, 2)) { Serial.println("ERR REFERENCE"); return; }
    stopMotion(); referenceX = values[0]; referenceY = values[1];
    aPosition = bPosition = 0; initialized = true;
    refreshCoordinateLimits();
    Serial.println("OK INIT"); reportState();
  } else if (!strncmp(text, "V ", 2)) {
    // A held key sends the same validated command every 100 ms. Re-parsing
    // its decimal numbers with strtod pauses the Uno for several pulse periods.
    if (lastVelocityText[0] && !strcmp(text, lastVelocityText)) {
      lastVelocityMs = millis();
      return;
    }
    if (!parseNumbers(text + 2, values, 2)) { stopMotion(); Serial.println("ERR VELOCITY"); return; }
    if (values[0] == 0 && values[1] == 0) { stopMotion(); return; }
    if (!initialized) {
      stopMotion(); Serial.println("ERR NOT_INITIALIZED"); return;
    }
    bool changed = requestedX != values[0] || requestedY != values[1];
    requestedX = values[0]; requestedY = values[1]; lastVelocityMs = millis();
    if (changed || !moving()) planVelocity();
    if (strlen(text) < sizeof(lastVelocityText)) strcpy(lastVelocityText, text);
    else lastVelocityText[0] = '\0';
  } else {
    stopMotion(); Serial.println("ERR COMMAND");
  }
}

void serviceMotion() {
  if (overrideActive && (unsigned long)(millis() - overrideStartedMs) >= overrideDurationMs) {
    stopMotion(); overrideActive = false; limitsEnabled = true;
    Serial.println("EVENT OVERRIDE_EXPIRED"); reportLimits(); reportState();
  }
  if ((requestedX != 0 || requestedY != 0) && (unsigned long)(millis() - lastVelocityMs) >= WATCHDOG_MS) {
    stopMotion(); Serial.println("EVENT WATCHDOG"); reportState(); return;
  }
  if (!moving()) return;
  unsigned long now = micros();
  if ((unsigned long)(now - lastTickUs) < tickIntervalUs) return;
  long x, y;
  motorPositionTicks(aPosition, bPosition, x, y);
  if (blockedAt(x, y) != blockedAxes) planVelocity();
  if (!moving() || (unsigned long)(now - lastTickUs) < tickIntervalUs) return;
  // No catch-up bursts. Position is counted only for pulses actually emitted.
  lastTickUs = now;
  phaseA += incrementA; phaseB += incrementB;
  int stepA = phaseA >= PHASE_ONE ? 1 : (phaseA <= -PHASE_ONE ? -1 : 0);
  int stepB = phaseB >= PHASE_ONE ? 1 : (phaseB <= -PHASE_ONE ? -1 : 0);
  long nextX, nextY;
  motorPositionTicks(aPosition + stepA, bPosition + stepB, nextX, nextY);
  if (nextX < guardMinX || nextX > guardMaxX || nextY < guardMinY || nextY > guardMaxY) {
    stopMotion(); initialized = false; Serial.println("EVENT POSITION_RANGE"); reportState(); return;
  }
  if (stepA) { phaseA -= stepA * PHASE_ONE; digitalWrite(A_PUL, LOW); }
  if (stepB) { phaseB -= stepB * PHASE_ONE; digitalWrite(B_PUL, LOW); }
  if (stepA || stepB) {
    delayMicroseconds(PULSE_WIDTH_US);
    digitalWrite(A_PUL, HIGH); digitalWrite(B_PUL, HIGH);
    aPosition += stepA; bPosition += stepB;
  }
}

void setup() {
  digitalWrite(A_PUL, HIGH); digitalWrite(B_PUL, HIGH);
  digitalWrite(A_DIR, HIGH); digitalWrite(B_DIR, HIGH);
  pinMode(A_PUL, OUTPUT); pinMode(B_PUL, OUTPUT); pinMode(A_DIR, OUTPUT); pinMode(B_DIR, OUTPUT);
  motor.attach(SERVO_PIN); motor.write(CLOSE_PULSE);
  refreshCoordinateLimits();
  Serial.begin(9600); reportReady(); reportState();
}
void loop() {
  serviceMotion();
  for (byte n = 0; n < 16 && Serial.available() > 0; ++n) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (inputOverflow) { stopMotion(); Serial.println("ERR OVERFLOW"); }
      else if (inputLength) { input[inputLength] = '\0'; processCommand(input); }
      inputLength = 0; inputOverflow = false;
    } else if (!inputOverflow) {
      if (inputLength < sizeof(input) - 1) input[inputLength++] = c;
      else inputOverflow = true;
    }
    serviceMotion();
  }
  if ((unsigned long)(millis() - lastStateMs) >= STATE_INTERVAL_MS && Serial.availableForWrite() >= 60) reportState();
  if (overrideActive && (unsigned long)(millis() - lastLimitsMs) >= 1000 && Serial.availableForWrite() >= 24) reportLimits();
}
