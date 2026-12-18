"""28 s, 120 BPM. A right-handed 2.5D camera rig, individual focus pulls and timed cues."""
import math
from math import sin, cos, pi, exp
from design import prepare, rgb, heading, INK, WHITE, S

def sat(v): return max(0.,min(1.,v))
def mix(a,b,u): return a+(b-a)*u
def fit(t,a,b): return sat((t-a)/(b-a))
def ease(x): return x*x*(3.-2.*x)
def smooth(t,a,b): return ease(fit(t,a,b))
def snap(t,a,b): return 1-(1-fit(t,a,b))**4
def accel(t,a,b): return fit(t,a,b)**3
def bump(t,a,w): return exp(-((t-a)/w)**2)
def spring(t,a,d=.6):
    x=fit(t,a,a+d)
    return 1-exp(-6.7*x)*cos(8.6*x)*(1-x)
def ease5(x): return x*x*x*(10+x*(-15+6*x))
def flight(t,a,b): return ease5(fit(t,a,b))

class Film:
    def __init__(self,gpu):
        self.g=gpu
        self.pl=gpu.plane
        prepare(self.g)
    def text(self,word,x,y,sz,weight=725,color=INK,alpha=1,track=None,center=False,grad=0,glint=-2,reveal=1.1,scale=1,soft=0,ang=0):
        if alpha<.002: return
        if track is None: track=-sz*.024
        key=(word,sz,weight,track)
        if key not in self.g.textures:
            self.g.upload(key,heading(*key))
        _,w,h=self.g.textures[key]
        w=w/S*scale
        if not center:x+=w/2-round(sz*.11)*scale
        self.pl(key,x,y,w,mode=2,rot=(0,0,ang),op=alpha,
                aux=(int(grad!=0),int(grad==2),glint,reveal),tint=(*rgb(color),1),soft=soft)
    def lines(self,t,start,end,x,y,words,size,dark=False,desc=None,direction=1):
        # Centre optical baselines. Subtle per-line delay, large colour sweep over the second line.
        for i,word in enumerate(words):
            a=start+i*.106
            s=snap(t,a,a+.63)
            v=smooth(t,a,a+.26)*(1-smooth(t,end-.39+i*.045,end-.06+i*.045))
            out=accel(t,end-.43+i*.04,end-.01+i*.04)
            self.text(word,x-direction*97*(1-s)-direction*160*out,y+i*size*1.17+43*(1-s)-35*out,size,
                weight=735,color=WHITE if dark else '#101735',alpha=v,scale=.95+.05*s,soft=(1-s)*4,
                grad=(2 if dark else 1) if i==1 else 0,glint=(t-a-.28)*1.08-.28)
        if desc:
            a=start+.26
            k=snap(t,a,a+.6)
            alpha=smooth(t,a,a+.25)*(1-smooth(t,end-.33,end-.06))
            self.text(desc,x+3,y+size*2.34+7+31*(1-k),31,475,'#c3ccf1' if dark else '#495675',
                      alpha,track=0)
    def badge(self,x,y,w,rot=(0,0,0),op=1,bars=(14,30,20),shadow=1):
        self.pl(None,x,y,w,w,rot,3,op,w*27/96,shadow,min(1,w/205),aux=(*bars,1))
    def page(self,id,x,y,w,rot,op=1,blur=0,sweep=1.7,shade=0,shadow=1.05):
        extra=fit(self.g.w,1920,3840)*sat(blur)
        self.pl(id,x,y,w,rot=rot,r=w*.024,op=op,soft=blur+extra,depth=1.28,shadow=shadow,aux=(shade,sweep,0,0))
    def detail(self,id,x,y,w,rot,op,r=30,shadow=1.,sweep=-2):
        self.pl(id,x,y,w,rot=rot,op=op,r=r,depth=.83,shadow=shadow,aux=(0,sweep,0,0))
    def intro(self,t):
        u=flight(t,.30,.89)
        across=flight(t,.51,1.06)
        out=flight(t,1.73,2.22)
        alpha=1-smooth(t,1.79,2.08)
        x=960-206*across
        y=540-14*across-635*out
        size=246+80*(1-across)-60*out
        self.badge(x,y,size,(22*(1-u)+54*out,31*(1-u),-10*(1-across)+12*out),
                   smooth(t,.45,.79)*alpha,shadow=.88)
        for i,(height,color) in enumerate([(14,'#2942ff'),(30,'#5151f2'),(20,'#05d1b2')]):
            intro=spring(t,-.14+.048*i,.55)
            mid=.53+.55*bump(t,.19+i*.048,.118)
            s=1-u
            px=x+(i-1)*mix(167,size*14/96,u)+s*(.5-i)*31
            py=y-4*size/96*u+(1-intro)*244+s*(i-1)*(-21)
            w=mix(108,size*7/96,u)
            h=mix(140+height*mid*15,height*size/96,u)*max(.16,intro)
            self.pl(None,px,py,w,h,(s*5,s*17,-9*s),4,1-smooth(t,.61,.88),w*.5,1.3*s,s*.68,aux=(t*2.45,0,0,0),tint=(*rgb(color),1))
        start=.71
        v=snap(t,start,1.21)
        self.text('群伴',933+95*(1-v),466+40*(1-v)-520*out,151,750,WHITE,
                  smooth(t,start,1.03)*alpha,track=-5,soft=3*(1-v))
        self.text('QQ 群聊 AI 助手',941,623+50*(1-v)-480*out,41,500,'#d5e4ff',
                  smooth(t,.84,1.14)*alpha,track=1.2)
    def group(self,t):
        enter=flight(t,1.79,2.59)
        u=fit(t,2.30,5)
        v=smooth(t,2.55,3.35)
        flip=flight(t,4.58,5.45)
        sh=bump(t,5.01,.205)
        x=1357-50*u+75*(1-enter)-733*flip
        y=553+17*u+734*(1-enter)-116*flip
        w=(1144+74*u-94*v)*(1-.54*(1-enter)-.24*sh)
        rot=(11+57*(1-enter)-10*u, -29+u*11-31*sh+48*flip, 6-4*u-13*flip)
        self.page("group",x,y,w,rot,smooth(t,1.80,2.26),1.95*v+2*sh,(t-2.04)*1.52-.35,.20*v)
        self.lines(t,2.12,4.94,125,433,["一个群，","一种性格。"],112,desc="角色、模型、回复规则，按群设定。")
        for i in range(3):
            a=2.67+i*.33
            p=spring(t,a,.73)
            o=flight(t,4.42+i*.062,4.98+i*.02)
            amount=smooth(t,a,a+.19)*(1-smooth(t,4.6+i*.045,4.92+i*.024))
            self.detail('map'+str(i),x-48+(-i+1)*27+85*(1-p)+210*o,y-149+i*165+49*(1-p)-154*o,
                (785+13*u)*(.72+.28*p-.31*o),(7+21*(1-p),-15+6*u-10*(1-p),4-2*u-4*o),amount,
                r=29,shadow=.83,sweep=(t-a)*1.95-1.1)
    def role(self,t):
        flip=flight(t,4.58,5.45)
        u=fit(t,5.06,8.5)
        sh=bump(t,5.01,.205)
        focus=smooth(t,5.42,6.01)
        out=flight(t,8.05,8.82)
        adjust=smooth(t,5.01,5.48)
        x=1307-733*flip+26*u-1460*out
        y=570-116*flip+26*u+360*out+76*adjust
        w=(1124+27*u-32*adjust)*(1-.24*sh+.31*out)
        rot=(1+6*u+32*out,-18-31*sh+48*flip-12*u+13*out,2-13*flip+8*u-19*out)
        self.page('role',x,y,w,rot,1-smooth(t,8.28,8.65),focus*2.1+2*sh,(t-5.02)*2-.3,.22*focus)
        self.lines(t,5.08,8.46,1301,415,["怎么聊，","你来写。"],119,desc="自定义称呼、语气和回复示例。",direction=-1)
        a=5.43
        p=spring(t,a,.83)
        idx=sum(t>f for f in [5.86,5.92,5.98,6.04,6.10,6.16,6.22,6.28,6.42,6.48,6.54,6.69,6.76,6.82,6.88,6.94,7.55])
        rise=flight(t,8.,8.56)
        self.detail('prompt'+str(idx),x+36-100*(1-p)-328*rise, y+57+99*(1-p)-150*rise, (948+45*u)*(.56+.44*p),
            (6+21*(1-p),13+16*(1-p)-9*u,-6+5*u-6*rise),smooth(t,a,a+.21)*(1-smooth(t,8.13,8.52)),r=35,shadow=1.24)
    def trigger(self,t):
        u=fit(t,8.45,11.45)
        enter=flight(t,8.11,8.91)
        out=flight(t,11.02,11.9)
        x=1601-202*u+1150*(1-enter)+1250*out
        y=431+152*u-426*(1-enter)-450*out
        self.page("group",x,y,1680-492*u-401*out,(19-11*u+26*out,-29+6*u-23*(1-enter),6+6*u+7*(1-enter)),
                  smooth(t,8.28,8.77)*(1-smooth(t,11.20,11.6)),2.7,2,.30,1.3)
        self.lines(t,8.48,11.43,119,409,["何时接话，","也由你定。"],111,True,desc="接话频率、冷却时间，都能调。")
        for i,at in enumerate([9.23,9.61,9.99]):
            a=8.62+i*.117
            p=spring(t,a,.61)
            o=flight(t,11.04+.055*i,11.64+.04*i)
            w=800*(.72+.28*p+.055*bump(t,at+.065,.092)-.03*bump(t,at-.04,.037))
            x=1320+40*(1-i)+36*u+285*(1-p)+1280*o
            y=359+i*178+76*(1-p)-214*o
            self.detail('rule%d%d'%(i,int(t>=at)),x,y,w,(8+15*(1-p),-12+4*u-8*o,5-3*u),
                smooth(t,a,a+.2)*(1-smooth(t,11.2+.04*i,11.61+.04*i)),shadow=.86,sweep=(t-at)*2-.72)
    def model(self,t):
        u=fit(t,11.5,14.5)
        p=flight(t,11.03,11.95)
        v=smooth(t,11.86,12.40)
        out=flight(t,14.07,14.95)
        x=455+86*u-1256*(1-p)+302*out
        y=543-27*u+392*(1-p)-1245*out
        self.page('model',x,y,1310-196*u+340*(1-p),(13-10*u,26-8*u,-10+7*u-17*out),
                  smooth(t,11.19,11.65)*(1-smooth(t,14.31,14.73)),1.85*v,1.8,.17*v)
        self.lines(t,11.58,14.48,1268,413,["模型按群选，","参数自己调。"],98,desc="多套 API 服务，按需切换。",direction=-1)
        switch=12.57
        for i in range(2):
            a=11.82+i*.15
            pop=spring(t,a,.75)
            q=flight(t,14.02+.08*i,14.78+.08*i)
            touch=sum(bump(t,13.04+j*.139,.045) for j in range(4))
            n=sum(t>=13.04+j*.139 for j in range(4))
            turn=bump(t,switch,.091)
            name=('temp'+str(4+n)) if i else ('model'+str(int(t>=switch)))
            self.detail(name,578+34*u-156*(1-pop)+15*i+234*q,
              437+258*i+64*(1-pop)-1280*q,(914+20*u)*(.64+.36*pop-.08*turn*(1-i)-.023*touch*i),
              (7+16*(1-pop)+turn*33*(1-i),14-8*u,-6+4*u-17*q),
              smooth(t,a,a+.18)*(1-smooth(t,14.22,14.68)),shadow=.96,sweep=(t-13.29)*2-.72)
    def memory(self,t):
        u=fit(t,14.46,18)
        enter=flight(t,14.09,14.98)
        leave=flight(t,17.48,18.22)
        v=smooth(t,14.99,15.78)
        x=1331-33*u-540*(1-enter)-326*leave
        y=567-54*u+1050*(1-enter)-110*leave
        self.page('memory',x,y,1205-90*u-402*leave,(17-12*u+27*(1-enter),-25+13*u,9-8*u+23*(1-enter)),
                  smooth(t,14.27,14.7)*(1-smooth(t,17.55,17.995)),2.02*v, (t-14.58)*2-.18, .17*v)
        self.lines(t,14.58,17.98,108,409,["聊到哪儿，","它还记得。"],111,desc="长期记忆，为每位成员单独建档。")
        for i in range(2):
            a=15.02+i*.77
            k=spring(t,a,.8)
            v=flight(t,17.49+i*.08,18.17+i*.09)
            self.detail(['reader','clue'][i],x-33+71*i+91*(1-k)-130*v,
                        y-72+274*i+64*(1-k)+154*v,(967-132*i)*(.70+.30*k-.31*v),
                        (7+15*(1-k),-12+7*u,4-4*u),smooth(t,a,a+.19)*(1-smooth(t,17.62+i*.05,18.01+i*.04)),shadow=1.04)
    def chat(self,t):
        exit=flight(t,22.03,22.72)
        op=smooth(t,17.85,18.27)*(1-smooth(t,21.91,22.10))
        self.text('推理读书会',960,145-80*exit+26*(1-snap(t,17.8,18.32)),61,650,WHITE,op,center=True)
        self.text('群聊示例',960,226-80*exit,27,520,'#b4c5ea',op,track=5,center=True)
        for j,a in enumerate([18.23,19.34,20.19]):
            p=spring(t,a,.70)
            tail=flight(t,21.97+j*.07,22.57+j*.08)
            show=smooth(t,a,a+.16)*(1-smooth(t,22.12+j*.05,22.48+j*.05))
            _,w,h=self.g.textures['msg'+str(j)]
            w=w/S*(.68+.32*p)
            x=1457-w*.5 if j==0 else 461+w*.5
            y=[409,641,829][j]+73*(1-p)-690*tail
            if j in (0,1):
                ix=1550 if not j else 368
                if j==0:
                    self.detail('user',ix,y,106,(0,0,0),show,r=53,shadow=.4)
                else:
                    self.badge(ix,y,106,op=show,shadow=.5)
                self.text('小舟' if j==0 else '小满',ix,y-92,29,550,'#dce5ff',show,center=True)
            self.detail('msg'+str(j),x,y,w,(12*(1-p)+22*tail,0,0),show,r=43,shadow=.75)
        for a,b,y in [(18.87,19.34,641),(19.92,20.19,829)]:
            amount=smooth(t,a,a+.12)*(1-smooth(t,b-.074,b+.02))
            self.detail('dots'+str(int((t-a)*8)%3),545,y,164,(0,0,0),amount,r=48,shadow=.4)
    def overview(self,t):
        e=flight(t,22.04,22.94)
        q=flight(t,24.38,25.29)
        fade=smooth(t,22.76,23.07)*(1-smooth(t,24.42,24.84))
        self.text('所有群聊，一处掌控。',960,143+(1-e)*90-181*q,86,720,WHITE,fade,center=True)
        for i,id in enumerate(['group','memory','role','model','home']):
            j=[-2,2,-1,1,0][i]
            a=22.14+.066*i
            s=flight(t,a,a+.81)
            f=flight(t,22.77,23.70)
            retreat=flight(t,24.10+.072*i,24.97+.072*i)
            off=abs(j)
            cx=960+j*(242+74*f)*(1-retreat)+175*j*(1-s)
            cy=633+741*(1-s)+22*off-138*retreat
            w=(1090-143*off+26*f)*(.73+.27*s-.86*retreat)
            self.page(id,cx,cy,w,(16*(1-s)+off*4+57*retreat,-25*j*(1-.19*f),j*(4.2-1.2*f)+6*(1-s)),
                      smooth(t,a,a+.36)*(1-smooth(t,a+2.43,a+2.85)),.64*off, (t-22.68)*1.26-.50, .13*off)
    def end(self,t):
        a=24.84
        k=spring(t,a,1.09)
        u=flight(t,25.16,25.99)
        op=smooth(t,a,a+.23)
        h=1-.10*exp(-3.3*max(0,t-25.3))
        pulses=[bump(t,25.50+i*.12,.104) for i in range(3)]
        bars=[14+9*pulses[0],30+6*pulses[1],20+11*pulses[2]]
        self.badge(960-176*u,526-77*u,235*(.41+.59*k)*h,(28*(1-k),-39*(1-k),9*(1-k)),op,bars,.82)
        self.text('群伴',948+183*(1-u),441,159,760,'#101935',smooth(t,25.38,25.91),soft=3*(1-u))
        tagline=snap(t,25.8,26.46)
        self.text('让 AI 更合群。',988,692+35*(1-tagline),64,630,INK,smooth(t,25.8,26.22),track=1.4,
                  center=True,grad=1,glint=(t-26.04)*1.44-.33)
    def draw(self,t):
        dark=1-smooth(t,1.80,2.2)+smooth(t,8.24,8.78)-smooth(t,11.17,11.72)+smooth(t,17.61,18.12)-smooth(t,24.76,25.21)
        focus=(smooth(t,1.83,2.43)-2*smooth(t,4.6,5.3)+2*smooth(t,8.1,8.89)-2*smooth(t,11.08,11.94)
               +2*smooth(t,14.08,14.94)-smooth(t,17.43,18.04))
        folds=.04+.06*sin(t*1.6)+.16*smooth(t,17.4,18.56)-.18*smooth(t,22.05,23.23)+.08*smooth(t,24.61,25.63)
        angle=sin(.85*t)*.18+.35*bump(t,5,.56)-.34*bump(t,8.47,.71)+.33*bump(t,14.46,.61)
        surge=.42*bump(t,2.025,.117)+.195*bump(t,11.45,.13)+.40*bump(t,25.07,.134)
        self.g.backdrop(t,dark,surge,focus,folds,angle)
        if t<2.2:self.intro(t)
        if 1.78<t<5.01:self.group(t)
        if 5.01<=t<8.74:self.role(t)
        if 8.19<t<11.80:self.trigger(t)
        if 11.06<t<14.88:self.model(t)
        if 14.18<t<18.17:self.memory(t)
        if 17.79<t<22.7:self.chat(t)
        if 22.07<t<25.3:self.overview(t)
        if 24.83<t:self.end(t)
    def frame(self,t,n=1):
        self.g.begin()
        for i in range(n):
            self.draw(t+((i+.5)/n-.5)*.58/60)
            self.g.sample(n)
        return self.g.finish()
