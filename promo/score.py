"""Original instrumental and interface foley. 120 bpm, 48 kHz. No samples required."""
import numpy as np
from numpy import pi, sin, cos, exp
from pathlib import Path
import soundfile as sf

out=Path(__file__).resolve().parents[1]/'.build'/'film'
out.mkdir(exist_ok=True,parents=True)
sr=48000
rng=np.random.default_rng(924)
N=28*sr
timeline=np.arange(N)/sr
def bus():return np.zeros((N,2))
pads,low,beat,mel,echo,room,fx=[bus() for _ in range(7)]
def seconds(d):return np.arange(round(d*sr))/sr
def hz(m):return 440*2**((m-69)/12)
def fade(t,start,dur):return .5-.5*cos(pi*np.clip((t-start)/dur,0,1))
def env(t,a,gate,r):return fade(t,0,a)*exp(-np.maximum(t-gate,0)/r)
def spec(x,hp,lp,slope=4):
    f=np.fft.rfftfreq(len(x),1/sr)
    filt=1/np.sqrt((1+(f/lp)**(slope*2))*(1+(hp/(f+.01))**(slope*2)))
    return np.fft.irfft(np.fft.rfft(x)*filt,n=len(x))
def noise(t,hp,lp):
    y=spec(rng.normal(size=len(t)),hp,lp)
    return y/(np.std(y)+1e-7)
def place(track,start,y,gain,pan=0,verb=0,delay=0):
    i=round(start*sr)
    a=max(i,0)
    b=min(i+len(y),N)
    if a>=b:return
    pan=np.clip(pan,-1,1)
    stereo=(y*gain)[a-i:b-i,None]*np.stack([np.sqrt(1-pan),np.sqrt(1+pan)],axis=-1)[a-i:b-i] if np.ndim(pan) else (y*gain)[a-i:b-i,None]*np.array([np.sqrt(1-pan),np.sqrt(1+pan)])
    track[a:b]+=stereo
    if verb:room[a:b]+=stereo*verb
    if delay:echo[a:b]+=stereo*delay
def bed(at,chord,length,gain):
    t=seconds(length+2.1)
    for j,m in enumerate(chord):
        for s in (-1,1):
            f=hz(m+s*(.027+j*.004))
            phi=2*pi*f*t+rng.uniform(0,pi*2)+.14*sin(2*pi*(.29+.027*j)*t)
            e=env(t,.29 if at>0 else .16,length-.18,.37)*(.83+.14*cos(2*pi*.48*t+j))
            x=sin(phi)+.31*sin(2*phi+.13*sin(t*3))+.11*sin(3*phi)+.075*sin(4*phi)*exp(-t*2.7)
            place(pads,at+.008*j,e*x,gain*(1-.072*j),s*(.40+j*.095),.34)
def bass(at,m,d,gain=.31):
    t=seconds(d+.33)
    ph=2*pi*hz(m)*(t+.0011*(1-exp(-86*t)))
    e=env(t,.011,d-.038,.052)*(.72+.28*exp(-t*15))
    sound=sin(ph)+.29*sin(ph*2)+.22*sin(ph*3)*(.48+.52*exp(-t*6))+.093*sin(ph*4)*exp(-t*9)
    place(low,at,np.tanh(sound*1.1)*e,gain)
def bell(at,m,amp=.105,pan=0,decay=.34,brite=1,verb=.48,delay=.46):
    t=seconds(6.2*decay+.03)
    f=hz(m)
    p=2*pi*f*t+.0033*(1-exp(-91*t))*f/18
    # soft FM tine and short, inharmonic strike
    y=sin(p+brite*(1.19*exp(-34*t)+.22*exp(-6*t))*sin(2*p+.8))
    y+=.20*sin(2.004*p+.7)*exp(-t*4.6)+.18*brite*sin(3.009*p)*exp(-t*13)
    y+=.093*brite*sin(4.97*p)*exp(-t*24)
    y*=env(t,.0038,.007,decay)
    place(mel,at,y,amp,pan,verb,delay)
def keys(at,notes,d,gain):
    t=seconds(d+1.4)
    for j,m in enumerate(notes):
        f=hz(m)
        ph=2*pi*f*t+.2*sin(3*t)+.35
        y=(.74*sin(ph+.52*exp(-14*t)*sin(2*ph))+.26*sin(ph*1.003)+.17*sin(2*ph)*exp(-10*t))
        y*=env(t,.012,d,.201)*exp(-1.33*t)
        place(mel,at+.011*j,y,gain*(1-.074*j),(-.54+j*.26),.41,.17)
def kick(at,gain=1):
    t=seconds(.56)
    ph=2*pi*(49*t+1.76*(1-exp(-46*t))+.41*(1-exp(-287*t)))
    e=fade(t,0,.0013)*exp(-t*10)*(1-fade(t,.235,.16))
    x=np.tanh(1.4*(sin(ph)+.23*sin(2*ph)*exp(-20*t)))*e
    x+=.17*noise(t,1350,6200)*exp(-t*520)*fade(t,0,.0007)
    place(beat,at,x,.69*gain)
def rim(at,gain):
    t=seconds(.29)
    p=2*pi*(208*t+.22*(1-exp(-t*130)))
    x=.31*sin(p)*exp(-t*39)+.23*sin(p*2.18)*exp(-t*71)+.18*sin(p*3.88)*exp(-t*114)
    x+=noise(t,990,7800)*(.53*exp(-t*91)+.19*exp(-t*24))
    x+=noise(t,530,1910)*.33*exp(-t*40)
    place(beat,at,fade(t,0,.0011)*x,gain,.025,.29)
    for j in range(3):
        y=noise(t,1010+j*290,5500)*exp(-t*(112-j*20))*fade(t,0,.0012)
        place(beat,at-.009+.008*j,y,gain*.24,(j-1)*.6,.23)
def hat(at,gain,pan,d=.028):
    t=seconds(6*d)
    x=noise(t,6500,14600)*.7+noise(t,9950,12300)*.24
    place(beat,at,x*env(t,.0018,.002,d),gain,pan,.13)
def swish(at,length,gain,direction=1):
    t=seconds(length)
    p=t/length
    e=fade(p,0,.60)*(1-fade(p,.59,.41))
    w=.7*noise(t,220,615)+.57*noise(t,600,1280)*p+.15*noise(t,2200,8400)
    w+=.42*noise(t,1600,3600)*np.exp(-((p-.68)/.154)**2)
    w+=.5*sin(2*pi*(132*t+180*t*p**2))
    place(fx,at-length*.63,e*w,gain,(p-.5)*1.51*direction,.48)
def tap(at,m,amp=.12,p=.18):
    t=seconds(.26)
    ph=2*pi*hz(m)*(t-.00135*(1-exp(-t*157)))
    x=(sin(ph)+.24*sin(ph*2.11)+.14*sin(ph*3.3))*exp(-t*44)
    x+=noise(t,2200,6000)*.39*exp(-t*330)
    place(fx,at,x*fade(t,0,.0014),amp,p,.17)
def rise(at,m,gain,d):
    t=seconds(d)
    p=2*pi*hz(m)*t
    x=(sin(p)+.38*sin(p*1.004)+.29*sin(p*2))*exp(-3.9*t/d)*fade(t,0,.027)
    place(fx,at-d,x[::-1]*fade(t,0,.11),gain,-.28,.44)

# Gmaj9 - A6/9 - Bm11 - F#m7, opening out into a sustained D6/9.
G=[50,55,59,66,69]
A=[52,57,61,66,71]
B=[54,57,62,66,73]
F=[49,57,61,64,69]
D=[50,57,62,66,76]
seq=[(0,D,38),(2,G,31),(4,A,33),(6,B,35),(8,F,30),(10,G,31),(12,A,33),
     (14,D,30),(16,G,31),(18,B,35),(20,A,33),(22,G,31),(23.5,A,33),(25,D,38)]
for i,(at,ch,root) in enumerate(seq):
    dur=(seq[i+1][0] if i+1<len(seq) else 28)-at
    bed(at,ch,dur,.041 if at<18 or at>=22 else .033)
    if at in (0,18,20,25):
        keys(at+.025,ch[:4],dur*.77,.075)
        bass(at+.04,root,dur*.7,.165)
    elif at>=22:
        keys(at,ch[:4],.75,.076)
        bass(at+.025,root,.81,.30)
        bass(at+1.,root+12,.27,.19)
    else:
        keys(at+.004,ch[1:4],.42,.064)
        keys(at+(1.26 if i%2 else .88),ch[1:4],.16,.044)
        bass(at+.01,root,.52)
        bass(at+.761,root+12,.16,.192)
        bass(at+1.024,root,.335,.296)
        if at not in [8,16]:
            bass(at+1.635,root+(7 if i%2 else 12),.23,.212)

# Low pulse and a restrained, syncopated percussion bed.
ducker=np.ones(N)
for bar in [2,4,6,8,10,12,14,16,22,24]:
    full=bar in (6,10,12,14,16,22)
    hits=[(0,1),(.762,.69),(1,.83),(1.635,.61)] if full else [(0,1),(1,.83)]
    if bar==16:hits=[(0,1),(.75,.67),(1,.82)]
    if bar==8:hits=[(0,1),(.50,.84),(1.25,.76)]
    if bar==24:hits=[(0,.89),(.375,.60)]
    for off,amp in hits:
        at=bar+off
        kick(at,amp*.86)
        i=round(at*sr)
        t=seconds(.25)
        ducker[i:i+len(t)]*=1-.69*amp*exp(-t*16)
    for b in [.5,1.5]:
        if bar+b<17.51 or 22<bar+b<24.49:
            rim(bar+b+.006,.122 if bar==2 else .162)
    if full:rim(bar+1.391,.038)
    for j in range(16):
        if bar+j*.125>=17.65 and bar<22 or bar+j*.125>24.5:continue
        if j%2 and not full:continue
        if j%4==0 and bar<6:continue
        swing=.014 if j%2 else .003
        g=[.019,.012,.046,.017][j%4]*rng.uniform(.83,1.15)
        hat(bar+j*.125+swing,g,(-.30 if j%2 else .24),.061 if j%8==6 else .019)
kick(25.012,.71)
for at,notes in [(0,[66,69,76]),(25.49,[66,69,76])]:
    for j,n in enumerate(notes):
        bell(at+.124*j,n,.145,[-.34,.05,.29][j],.52 if j==2 else .36,1.1,.56,.55)
bell(.762,74,.14,.10,.54)
bell(26.012,74,.13,-.09,.58,.74,.56,.39)
for at,n,level,d in [
  (2.014,71,1,.30),(2.38,69,.55,.16),(2.748,74,.97,.23),(3.124,76,.68,.19),(3.49,78,.88,.29),
  (4.24,76,.89,.26),(4.63,73,.57,.19),(5.01,69,1,.38),(5.753,64,.62,.20),
  (6.012,66,.78,.26),(6.375,69,.70,.20),(6.76,73,.96,.24),(7.26,74,.83,.32),(7.88,69,.50,.17),
  (8.51,73,.93,.33),(9.23,69,.66,.19),(9.61,73,.59,.18),(9.99,74,.97,.4),
  (10.50,78,.80,.24),(10.87,76,.75,.19),(11.505,71,1,.33),
  (12.,69,.78,.21),(12.38,71,.46,.16),(12.625,73,.81,.25),(13.,76,1,.32),(13.75,81,.55,.28),
  (14.,78,.78,.19),(14.50,76,.93,.29),(15.025,74,.89,.3),(15.78,69,.73,.26),
  (16.01,71,.83,.26),(16.38,74,.78,.22),(16.754,78,.91,.28),(17.265,76,.71,.31),
  (18.03,74,.76,.45),(18.77,69,.47,.29),(19.50,66,.60,.41),(20.01,64,.68,.44),(21.25,69,.75,.31),
  (22.25,71,.69,.20),(22.51,74,.95,.22),(22.88,78,.78,.18),(23.26,81,.67,.31),
  (23.76,76,.95,.28),(24.25,73,.8,.23),(24.625,69,.69,.24)]:
    bell(at,n,.114*level,.23*sin(at*2.4),d,.86,.51,.54)

for at,level in [(2,.056),(5,.051),(8.48,.064),(11.48,.056),(14.5,.058),(17.87,.045),(22.48,.061),(24.93,.057)]:
    swish(at,.69,level*(.70 if at in (2,8.48,22.48) else .58),1 if at in [2,8.48,14.5,22.48] else -1)
    rise(at,69,.057,.59)
    rise(at,76,.035,.84)
for i,at in enumerate([2.706,3.036,3.366,5.51,8.69,8.81,8.93,11.87,12.02,15.08,15.82]):
    tap(at,[59,62,66,64,61,64,69,61,64,66,71][i],.090,.35 if at<4 or 8<at<10 or at>15 else -.34)
for j,at in enumerate([5.86,5.92,5.98,6.04,6.10,6.16,6.22,6.28,6.42,6.48,6.54,6.69,6.76,6.82,6.88,6.94]):
    f=rng.uniform(-4,4)
    tap(at,87+f,.018*rng.uniform(.65,1.07),-.29+j*.015)
    t=seconds(.035)
    place(fx,at,noise(t,1840,5900)*exp(-t*316)*fade(t,0,.0006),.037,-.29+j*.015,.17)
for j,at in enumerate([9.23,9.61,9.99,12.57,13.04,13.179,13.318,13.457]):
    tap(at,[76,81,86,73,69,71,73,76][j],.122 if j<4 else .086,.33 if j<3 else -.16)
for i,at in enumerate([18.275,19.385,20.235]):
    tap(at,[62,64,69][i],.12,[.3,-.23,-.23][i])
    bell(at+.022,[78,76,73][i],.096,[.27,-.24,-.24][i],.159,.6,.3,.18)
for i in range(5): tap(22.58+.082*i,[55,59,62,66,69][i],.068,(-1)**i*.23)

# Cross-delay and a short, diffuse stereo space, brighter near the attack.
wet=bus()
for j in range(1,7):
    i=round(.375*j*sr)
    wet[i:]+=echo[:-i,::-1 if j%2 else 1]*(.56**j)
room+=wet*.37
for i in range(2):
    t=seconds(2.5)
    ir=(noise(t,180,4000)*exp(-t*3.58)+noise(t,350,9700)*exp(-t*9.4)*.63)*fade(t,.019,.043)
    ir/=np.linalg.norm(ir)
    for j in [.016,.032,.057,.081]:
        ir[int((j+i*.0031)*sr)]+=.205
    n=1<<(len(ir)+N-1).bit_length()
    impulsed=np.fft.irfft(np.fft.rfft(ir,n)*np.fft.rfft(.73*room[:,i]+.27*room[:,1-i],n),n)[:N]
    wet[:,i]+=impulsed*.43

mix=beat+fx+mel+wet+(pads+low)*ducker[:,None]
mix*=fade(timeline,0,.014)[:,None]*(1-fade(timeline,26.57,27.975-26.57))[:,None]
for i in range(2):mix[:,i]=spec(mix[:,i],28,17200)
mix=np.tanh(mix*1.35)
mix*=.83/np.max(abs(mix))
print('peak, rms, L/R correlation',np.max(abs(mix)),np.sqrt(np.mean(mix**2)),np.corrcoef(mix.T)[0,1])
sf.write(out/'soundtrack.wav',mix,sr,subtype='PCM_24')
