// UI extensions to the certified continuous CoreXY engine. CFG/POS/T stay compatible.
// Manual reference: physically center before USB connection/reset. No homing.
#include <Servo.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

const byte A_PUL=2, B_PUL=3, A_DIR=5, B_DIR=6, SERVO_PIN=9;

const bool INVERT_A=false, INVERT_B=false;

const int OPEN_PULSE=115, CLOSE_PULSE=180; // Preserved angles (degrees)

const float BED_X_MM = 1500, BED_Y_MM = 1500, STEPS_PER_MM = 6.7546;

const float START_X_MM=BED_X_MM/2, START_Y_MM=BED_Y_MM/2;

const float MAX_SPEED_MM_S = 300;
const float MIN_SPEED_MM_S = 150;
const float ACCEL_MM_S2=200, TARGET_GAIN=3;

const unsigned long WATCHDOG_MS=700;

Servo motor;
long posA=0,posB=0;
float referenceX=START_X_MM, referenceY=START_Y_MM;
float boundMinX=0,boundMaxX=BED_X_MM,boundMinY=0,boundMaxY=BED_Y_MM;
bool limitsEnabled=true,overrideActive=false;
unsigned long overrideStarted=0,overrideDuration=0,lastLimitsReport=0;
const float NUMERIC_GUARD_MM=1000000.0;
void reportBounds(){
 Serial.print("BOUNDS ");Serial.print(boundMinX,3);Serial.print(' ');Serial.print(boundMaxX,3);
 Serial.print(' ');Serial.print(boundMinY,3);Serial.print(' ');Serial.println(boundMaxY,3);
}
void reportLimits(){
 unsigned long elapsed=millis()-overrideStarted;
 unsigned long remaining=overrideActive&&elapsed<overrideDuration?overrideDuration-elapsed:0;
 Serial.print("LIMITS ");Serial.print(limitsEnabled?1:0);Serial.print(' ');Serial.println(remaining);
 lastLimitsReport=millis();
}
bool numbers(char* s,float* values,byte count){
 char* end;
 for(byte i=0;i<count;i++){
  if(i&&*s!=' '&&*s!='\t')return false;
  double value=strtod(s,&end);
  if(end==s||!isfinite(value)||fabs(value)>NUMERIC_GUARD_MM)return false;
  values[i]=value;s=end;
 }
 while(*s==' '||*s=='\t')s++;
 return *s==0;
}

float tx=START_X_MM,ty=START_Y_MM,vx=0,vy=0,phaseA=0,phaseB=0;

bool servoOpen=false, active=false, fault=false;

unsigned long lastCommand=0,lastTick=0,lastReport=0;

char input[112]; byte used=0; bool overflow=false;

float xPosition(){return referenceX+((float)posA+posB)/(2*STEPS_PER_MM);}
float yPosition(){return referenceY+((float)posA-posB)/(2*STEPS_PER_MM);}

void halt(){active=false;vx=vy=phaseA=phaseB=0;tx=xPosition();ty=yPosition();}
void report(){
  Serial.print("POS ");Serial.print(xPosition(),3);Serial.print(' ');
  Serial.print(yPosition(),3);Serial.print(' ');Serial.print(servoOpen?1:0);
  Serial.print(' ');Serial.print(active?1:0);Serial.print(' ');Serial.println(fault?1:0);
}

void config(){Serial.print("CFG ");Serial.print(BED_X_MM,3);Serial.print(' ');
 Serial.print(BED_Y_MM,3);Serial.print(' ');Serial.println(STEPS_PER_MM,4);
}

bool parseTarget(char* s,float &x,float &y){
 char *end;double a=strtod(s,&end);if(end==s)return false;
 s=end;double b=strtod(s,&end);if(end==s)return false;
 while(*end==' '||*end=='\t')end++;
 if(*end||!isfinite(a)||!isfinite(b))return false;
 x=a;y=b;if(fabs(x)>NUMERIC_GUARD_MM||fabs(y)>NUMERIC_GUARD_MM)return false;
 if(!limitsEnabled)return true;
 float oldX=xPosition(),oldY=yPosition();
 return (x>=boundMinX||x>=oldX)&&(x<=boundMaxX||x<=oldX)&&
        (y>=boundMinY||y>=oldY)&&(y<=boundMaxY||y<=oldY);
}

void command(char* s){
 if(!strcmp(s,"Q")){config();Serial.println("CAPS RIPPLE_UI_1 INIT BOUNDS OVERRIDE");reportBounds();reportLimits();return;}
 if(!strncmp(s,"INIT ",5)){
  float v[2];
  if(active||servoOpen){Serial.println("ERR CLOSE_BEFORE_INIT");return;}
  if(!numbers(s+5,v,2)){Serial.println("ERR REFERENCE");return;}
  halt();posA=posB=0;referenceX=v[0];referenceY=v[1];fault=false;tx=referenceX;ty=referenceY;
  Serial.println("OK INIT");report();return;
 }
 if(s[0]=='B'&&s[1]==' '){
  halt();float v[4];
  if(!numbers(s+2,v,4)||v[0]>=v[1]||v[2]>=v[3]){Serial.println("ERR BOUNDS");return;}
  boundMinX=v[0];boundMaxX=v[1];boundMinY=v[2];boundMaxY=v[3];
  Serial.println("OK BOUNDS");reportBounds();return;
 }
 if(s[0]=='O'&&s[1]==' '){
  halt();float v[1];
  if(!numbers(s+2,v,1)||v[0]<0||v[0]>600000||(v[0]>0&&v[0]<1000)){Serial.println("ERR OVERRIDE_DURATION");return;}
  overrideActive=v[0]>0;limitsEnabled=!overrideActive;
  overrideStarted=millis();overrideDuration=(unsigned long)v[0];reportLimits();report();return;
 }
 if(!strcmp(s,"S")){halt();return;}
 if(!strcmp(s,"L")){halt();servoOpen=false;motor.write(CLOSE_PULSE);return;}
 if(!strcmp(s,"H")){servoOpen=true;motor.write(OPEN_PULSE);return;}
 if(s[0]=='T'&&s[1]==' '){
  if(!servoOpen||fault){halt();Serial.println("ERR SERVO_OR_REFERENCE");return;}
  float x,y;
  if(!parseTarget(s+2,x,y)){halt();return;}   tx=x;ty=y;lastCommand=millis();active=true;
 }
}

void readCommands(){
 // Bounded RX work prevents an input flood starving the step scheduler.
 for(byte i=0;i<32&&Serial.available();i++){
  char c=Serial.read();
  if(c=='\n'||c=='\r'){
   if(overflow)halt();else if(used){input[used]=0;command(input);}
   used=0;overflow=false;
  }else if(!overflow){if(used<sizeof(input)-1)input[used++]=c;else overflow=true;}
 }
}

bool allowed(long a,long b){
 float x=referenceX+((float)a+b)/(2*STEPS_PER_MM);
 float y=referenceY+((float)a-b)/(2*STEPS_PER_MM);
 if(fabs(x)>NUMERIC_GUARD_MM||fabs(y)>NUMERIC_GUARD_MM)return false;
 if(!limitsEnabled)return true;
 float oldX=xPosition(),oldY=yPosition();
 return (x>=boundMinX||x>=oldX)&&(x<=boundMaxX||x<=oldX)&&
        (y>=boundMinY||y>=oldY)&&(y<=boundMaxY||y<=oldY);
}

void tick(float dt){
  if(!active)return;
  float dx=tx-xPosition(),dy=ty-yPosition(),distance=sqrt(dx*dx+dy*dy);

  // The mechanism is quantized; a sub-step capture radius prevents hunting.
  if(distance<=0.30f&&sqrt(vx*vx+vy*vy)<1.0f){halt();return;}

  float trackingSpeed = fmax(
    MIN_SPEED_MM_S,
    TARGET_GAIN * distance
  );

  float brakingSpeed = sqrt(2 * ACCEL_MM_S2 * distance);

  float speed = fmin(
    MAX_SPEED_MM_S,
    fmin(trackingSpeed, brakingSpeed)
  );

  float wantX=distance>0?speed*dx/distance:0, wantY=distance>0?speed*dy/distance:0;
  float ax=wantX-vx,ay=wantY-vy,change=sqrt(ax*ax+ay*ay),limit=ACCEL_MM_S2*dt;
  if(change>limit){ax*=limit/change;ay*=limit/change;}

  vx+=ax;vy+=ay;
  // Preserve the certified 1-ms scheduler and pulse widths. Bound demand to
  // one pulse per motor/tick so phase debt cannot reverse an axis long after a turn.
  float da=(vx+vy)*STEPS_PER_MM*dt,db=(vx-vy)*STEPS_PER_MM*dt;
  float pulseDemand=fmax(fabs(da),fabs(db));
  if(pulseDemand>1){da/=pulseDemand;db/=pulseDemand;}
  phaseA+=da;phaseB+=db;

  int sa=phaseA>=1?1:(phaseA<=-1?-1:0);
  int sb=phaseB>=1?1:(phaseB<=-1?-1:0);
  if(!sa&&!sb)return;

  // Check every emitted pulse endpoint, even while braking/reversing.
  if(!allowed(posA+sa,posB+sb)){halt();fault=true;return;}
  if(sa)digitalWrite(A_DIR,((sa>0)^INVERT_A)?HIGH:LOW);
  if(sb)digitalWrite(B_DIR,((sb>0)^INVERT_B)?HIGH:LOW);
  delayMicroseconds(20);

  if(sa)digitalWrite(A_PUL,LOW);
  if(sb)digitalWrite(B_PUL,LOW);
  delayMicroseconds(20);

  if(sa){digitalWrite(A_PUL,HIGH);posA+=sa;phaseA-=sa;}
  if(sb){digitalWrite(B_PUL,HIGH);posB+=sb;phaseB-=sb;}
}

void setup(){
 digitalWrite(A_PUL,HIGH);digitalWrite(B_PUL,HIGH);
 pinMode(A_PUL,OUTPUT);pinMode(B_PUL,OUTPUT);pinMode(A_DIR,OUTPUT);pinMode(B_DIR,OUTPUT);
 motor.attach(SERVO_PIN);motor.write(CLOSE_PULSE);
 Serial.begin(115200);Serial.println("BOOT RIPPLE_UI_1");lastTick=micros();
}

void loop(){
 readCommands();
 if(overrideActive&&(unsigned long)(millis()-overrideStarted)>=overrideDuration){
  halt();overrideActive=false;limitsEnabled=true;Serial.println("EV OVERRIDE_EXPIRED");reportLimits();
 }
 if(overrideActive&&(unsigned long)(millis()-lastLimitsReport)>=1000&&Serial.availableForWrite()>=24)reportLimits();
 if(active&&(unsigned long)(millis()-lastCommand)>WATCHDOG_MS)halt();
 unsigned long now=micros(),elapsed=now-lastTick;
 if(elapsed>=1000){
  lastTick=now;
  // Never catch up with a burst after a delayed scheduler iteration.
  if(elapsed>20000){halt();fault=true;}else tick(elapsed*0.000001f);
 }
 // ~5 reports/sec. Never wait for UART buffer space in the motion loop.
 if((unsigned long)(millis()-lastReport)>=200&&Serial.availableForWrite()>=58){
  lastReport=millis();report();
 }
}
