"""Resolution-independent typesetting and foreground control artwork for the film."""
from functools import lru_cache
from math import cos, sin, pi
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from PIL.ImageColor import getrgb
S=2
INK='#111b38'
SUB='#51617b'
BLUE='#3453ea'
MINT='#009980'
LINE='#dbe2f1'
WHITE='#ffffff'
PALE='#f1f5fc'
FONT='C:/Windows/Fonts/NotoSansSC-VF.ttf'

@lru_cache(80)
def font(s,weight):
    ft=ImageFont.truetype(FONT,round(S*s))
    ft.set_variation_by_axes([weight])
    return ft

def rgb(s):
    return tuple(c/255 for c in getrgb(s))

def coords(*p):
    return tuple(round(S*x) for x in p)

class Art:
    def __init__(self,w,h,bg=WHITE):
        self.image=Image.new('RGBA',coords(w,h),bg)
        self.d=ImageDraw.Draw(self.image)
    def rect(self,x,y,w,h,r,fill,stroke=None,n=1):
        self.d.rounded_rectangle(coords(x,y,x+w,y+h),radius=r*S,fill=fill,outline=stroke,width=round(n*S))
    def line(self,pts,c,n=2):
        self.d.line([coords(*p) for p in pts],c,width=round(S*n),joint='curve')
        for x,y in [pts[0],pts[-1]]:
            self.circle(x,y,n*.5,c)
    def circle(self,x,y,r,c,stroke=None,n=1):
        self.d.ellipse(coords(x-r,y-r,x+r,y+r),c,outline=stroke,width=round(n*S))
    def label(self,x,y,word,size,weight=520,c=INK,align='l'):
        self.d.text(coords(x,y+size*.365),word,font=font(size,weight),fill=c,anchor=align+'s')
    def check(self,x,y,c=WHITE,width=3,sc=1):
        self.line([(x-10*sc,y),(x-3*sc,y+7*sc),(x+11*sc,y-8*sc)],c,width)

def icon(a,kind,x,y,color=WHITE,s=1):
    def line(*pt):
        a.line([(x+xx*s,y+yy*s) for xx,yy in pt],color,2.55*s)
    def circle(dx,dy,r,fill=None):
        a.circle(x+dx*s,y+dy*s,r*s,fill,color,s*2.4)
    if kind=='book':
        for i in [-1,1]:
            line((0,-13),(8*i,-17),(21*i,-17),(21*i,14),(10*i,14),(0,18),(0,-13))
    if kind=='camera':
        a.rect(x-22*s,y-14*s,44*s,30*s,6*s,None,color,2.5*s)
        circle(0,1,9)
        line((-11,-14),(-7,-20),(6,-20),(11,-14))
        circle(14,-7,1,color)
    if kind=='bike':
        circle(-15,6,10)
        circle(16,6,10)
        line((-15,6),(-6,-9),(9,-9),(0,6),(-15,6),(-6,-9),(-9,-15))
        line((-14,-15),(-5,-15))
        line((0,6),(-6,-9))
        line((16,6),(6,-17),(15,-17))
    if kind=='pen':
        line((-15,7),(8,-16),(16,-8),(-7,15),(-17,17),(-15,7))
        line((3,-11),(11,-3))
    if kind=='star':
        for k in [1,-1]:
            line((0,-20),(5*k,-5),(18,0) if k==1 else (-18,0),(5*k,5),(0,20))
    if kind=='user':
        circle(0,-8,8)
        a.d.arc(coords(x-15*s,y+5*s,x+15*s,y+31*s),180,360,color,round(2.6*S*s))
    if kind=='brain':
        for j,h in enumerate([8,16,11]):
            line((12*(j-1),-h),(12*(j-1),h))

def heading(word,size,weight,tracking):
    face=font(size,weight)
    widths=[face.getlength(c)/S for c in word]
    w=sum(widths)+tracking*(len(word)-1)
    pad=round(size*.11)
    a=Art(round(w)+2*pad,round(size*1.43),(255,255,255,0))
    xx=pad
    for c,d in zip(word,widths):
        a.label(xx,size*.70,c,size,weight,WHITE)
        xx+=d+tracking
    return a.image

def prepare(g):
    def add(k,a): g.upload(k,a.image)
    for k in ['home','group','model','memory','role']:
        g.upload(k, Image.open(Path(__file__).with_name('screens')/(k+'.png')))
    for j,(group,person,symbol,color,bg) in enumerate([
        ('推理读书会','书友小满','book',BLUE,'#edf0ff'),
        ('周末骑行社','领骑员阿远','bike','#047f72','#e1f8f2'),
        ('城市摄影群','摄影师阿光','camera','#8245dc','#f1eaff')]):
        a=Art(668,118)
        a.rect(23,21,76,76,24,bg)
        icon(a,symbol,61,59,color,1.05)
        a.label(121,58,group,36,650)
        a.line([(341,59),(383,59)],'#aab6cd',3)
        a.line([(372,48),(383,59),(372,70)],'#aab6cd',3)
        a.label(434,58,person,36,600,color)
        add('map'+str(j),a)
    prompt="只聊读过的章节。给线索，别剧透。"
    for i in range(len(prompt)+2):
        a=Art(830,338)
        a.label(40,53,'角色提示词',30,610,BLUE)
        a.label(788,53,'书友小满',29,500,SUB,'r')
        a.rect(35,94,760,114,18,'#f8faff','#677cf9',2.4)
        a.label(59,149,prompt[:i],42,580)
        if i<len(prompt)+1:
            x=60+font(42,580).getlength(prompt[:i])/S
            a.rect(x,126,3,50,1,BLUE)
        a.label(41,269,'称呼',28,520,SUB)
        a.label(132,268,'小满',34,680)
        a.line([(321,251),(321,287)],LINE,2)
        a.label(368,269,'语气',28,520,SUB)
        a.label(463,268,'简短，俏皮',34,680)
        add('prompt'+str(i),a)
    for i,s in enumerate(['被 @ 时回复','启用关键词触发','根据上下文自动接话']):
        for on in [0,1]:
            a=Art(665,121)
            a.rect(37,35,51,51,12,BLUE if on else WHITE, BLUE if on else '#c0c9db',3)
            if on:a.check(62,61,WHITE,4.6,1.32)
            a.label(120,60,s,40,635 if on else 490,INK if on else SUB)
            if i==1:
                a.rect(466,32,161,58,29,'#ebefff')
                a.label(546,60,'线索',29,620,BLUE,'m')
            add('rule%d%d'%(i,on),a)
    for idx,service,model in [(0,'通义千问','qwen-plus'),(1,'DeepSeek','deepseek-chat')]:
        a=Art(776,214)
        a.label(40,56,'API 服务',30,540,SUB)
        a.label(261,56,service,39,650)
        a.line([(75+620,53),(707,65),(719,53)],SUB,3)
        a.line([(39,107),(736,107)],LINE,1.5)
        a.label(40,158,'模型 ID',30,540,SUB)
        a.label(261,156,model,40,610,BLUE)
        add('model'+str(idx),a)
    for n in range(4,9):
        a=Art(776,144)
        a.label(40,69,'温度',34,560,SUB)
        a.label(261,67,'0.%d0'%n,54,670)
        a.rect(557,32,79,79,19,'#eef2ff')
        a.line([(582,71),(610,71)],BLUE,3.5)
        a.rect(657,32,79,79,19,BLUE)
        a.line([(682,71),(710,71)],WHITE,3.5)
        a.line([(696,57),(696,85)],WHITE,3.5)
        add('temp'+str(n),a)
    a=Art(854,324)
    a.circle(81,77,44,'#e6edff')
    icon(a,'user',81,77,BLUE,1.15)
    a.label(150,75,'小舟',42,680)
    a.label(809,76,'成员档案',30,540,SUB,'r')
    a.line([(44,143),(811,143)],LINE,1.5)
    a.label(45,188,'事实与偏好',27,600,BLUE)
    a.label(43,252,'在读《雨夜来信》，刚读完第三章。',43,620)
    add('reader',a)
    a=Art(735,112)
    a.circle(56,56,26,'#dcf7f2')
    a.check(56,56,MINT,4,1.02)
    a.label(107,55,'相处方式',27,540,SUB)
    a.label(257,55,'只给线索，不提前揭晓谜底。',33,610)
    add('clue',a)
    for j,word in enumerate(['我漏掉了什么线索吗？','只说到第三章哦。','下了一夜雨，门口那把伞却是干的。']):
        a=Art(80+len(word)*52,142,BLUE if j==0 else WHITE)
        a.label(48,69,word,52,555,WHITE if j==0 else INK)
        add('msg'+str(j),a)
    for k in range(4):
        a=Art(164,100)
        for j in range(3):
            a.circle(49+33*j,49,10,BLUE if j==k else '#c8d2f5')
        add('dots'+str(k),a)
    a=Art(96,96,'#e6edff')
    icon(a,'user',48,48,BLUE,1.35)
    add('user',a)
    a=Art(88,88,(0,0,0,0))
    icon(a,'book',44,44,WHITE,1.8)
    add('book',a)
