"""Small offscreen D3D11 compositor for Windows. All rendering is local."""
import ctypes as c
from functools import lru_cache
from pathlib import Path
from math import sin, cos, radians
import numpy as np

P, I, U, F, V = c.c_void_p, c.c_int, c.c_uint, c.c_float, None
ref = c.byref

def check(hr):
    if hr < 0:
        raise RuntimeError(f'HRESULT 0x{hr & 0xffffffff:08x}')

@lru_cache(None)
def method(obj, slot, result, args):
    addr = c.cast(obj, c.POINTER(c.POINTER(P)))[0][slot]
    return c.WINFUNCTYPE(result,P,*args)(addr)

def com(obj, slot, result, args, *params):
    return method(obj.value, slot, result, args)(obj, *params)

def adapter():
    factory = P()
    import uuid
    guid = uuid.UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le
    check(c.windll.dxgi.CreateDXGIFactory1(guid,ref(factory)))
    a=P()
    for i in range(12):
        if com(factory,12,I,(U,P),i,ref(a))<0: break
        data=c.create_string_buffer(512)
        check(com(a,10,I,(P,),data))
        label=c.wstring_at(data)
        if 'NVIDIA' in label or 'Radeon RX' in label:
            print('D3D11',label,flush=True)
            return a
    return None

def compile_shader(code, entry, profile):
    shader, log = P(), P()
    result=c.windll.d3dcompiler_47.D3DCompile(code,len(code),None,None,None,entry,profile,32768,0,ref(shader),ref(log))
    if log: print(c.string_at(com(log,3,P,())).decode())
    check(result)
    return com(shader,3,P,()),com(shader,4,c.c_size_t,())

class InitData(c.Structure):
    _fields_=[('data',P),('pitch',U),('slice',U)]
class Mapping(c.Structure):
    _fields_=[('data',P),('pitch',U),('depth',U)]

def f4(*a):
    return (F*len(a))(*a)
def ui(*a):
    return (U*len(a))(*a)

class GPU:
    def __init__(self, width=1920,height=1080):
        self.w,self.h = width,height
        self.dev,self.ctx=P(),P()
        vid=adapter()
        check(c.windll.d3d11.D3D11CreateDevice(vid,0 if vid else 1,None,0,None,0,7,ref(self.dev),None,ref(self.ctx)))
        def build(slot,kinds,*args):
            o=P()
            check(com(self.dev,slot,I,kinds+(P,),*args,ref(o)))
            return o
        self.build=build
        def setstate(slot,types,*args):
            com(self.ctx,slot,V,types,*args)
        self.call=setstate
        buf=build(3,(P,P),ui(128,0,4,0,0,0),None)
        self.buf=buf
        code=Path(__file__).with_name("studio.hlsl").read_bytes()
        vs=build(12,(P,c.c_size_t,P),*compile_shader(code,b'vs',b'vs_5_0'),None)
        self.ps={k:build(15,(P,c.c_size_t,P),*compile_shader(code,k.encode(),b'ps_5_0'),None)
                 for k in ['sky','layer','sampleFrame','outputFrame']}
        setstate(11,(P,P,U),vs,None,0)
        setstate(24,(U,),5) # triangle strip
        for n in (7,16):
            setstate(n,(U,U,P),0,1,ref(buf))
        rs=build(22,(P,),ui(3,1,0,0,0,0,1,0,0,0))
        setstate(43,(P,),rs)
        setstate(44,(U,P),1,f4(0,0,width,height,0,1))
        ss=build(23,(P,),ui(0x55,3,3,3,0,8,1,0,0,0,0,0,0x7f7fffff))
        setstate(10,(U,U,P),0,1,ref(ss))
        def blend(src,dest):
            return build(20,(P,),ui(0,0,*([1,src,dest,1,2,1,1,15]*8)))
        self.alpha=blend(5,6)
        self.add=blend(2,2)
        self.image=self.texture(width,height,28,40)
        self.acc=self.texture(width,height,10,40)
        self.final=self.texture(width,height,28,32)
        self.reader=self.texture(width,height,28,0,3,0x20000)
        self.imgRT,self.accRT,self.finalRT=[build(9,(P,P),o,None) for o in [self.image,self.acc,self.final]]
        self.imgView,self.accView=[build(7,(P,P),o,None) for o in [self.image,self.acc]]
        self.textures={}
        self.empty=P()
        self.last=None
        self.base=(width,height,0,0)

    def texture(self,w,h,fmt,bind,usage=0,access=0,mip=False):
        desc=ui(w,h,0 if mip else 1,1,fmt,1,0,usage,bind,access,int(mip))
        return self.build(5,(P,P),desc,None)

    def upload(self,key,im):
        if key in self.textures: return self.textures[key]
        im=im.convert("RGBA")
        w,h=im.size
        tex=self.texture(w,h,28,40,mip=True)
        data=im.tobytes()
        self.call(48,(P,U,P,P,U,U),tex,0,None,data,w*4,0)
        view=self.build(7,(P,P),tex,None)
        self.call(54,(P,),view)
        self.textures[key]=(view,w,h)
        return view,w,h

    def target(self,rt,blend):
        self.bind(self.empty)
        self.call(33,(U,P,P),1,ref(rt),None)
        self.call(35,(P,P,U),blend,None,0xffffffff)

    def bind(self,tex):
        if tex!=self.last:
            self.call(8,(U,U,P),0,1,ref(tex))
            self.last=tex

    def program(self,ps):
        self.call(9,(P,P,U),self.ps[ps],None,0)

    def draw(self,*floats):
        data=(F*32)(*self.base,*floats)
        self.call(48,(P,U,P,P,U,U),self.buf,0,None,data,0,0)
        self.call(13,(U,U),4,0)

    def full(self,*args):
        self.draw(960,540,1920,1080,1,0,0,0,0,1,0,0,0,0,0,0,*args)

    def begin(self):
        self.call(50,(P,P),self.accRT,f4(0,0,0,0))

    def backdrop(self,t,dark,surge=0,focus=0,fold=0,phase=0):
        self.time=t
        self.base=(self.w,self.h,t,dark)
        self.target(self.imgRT,self.alpha)
        self.program('sky')
        self.full(surge,focus,fold,phase)
        self.program('layer')

    def plane(self,key,x,y,w,h=None,rot=(0,0,0),mode=1,op=1,r=24,shadow=1,depth=1,soft=0,aux=(0,0,0,0),tint=(1,1,1,1)):
        if op<.002 or w<.1: return
        if key is not None:
            tex,tw,th=self.textures[key]
            if h is None: h=w*th/tw
            self.bind(tex)
        rx,ry,rz=map(radians,rot)
        a,b,cx,dx,e,f=cos(rx),sin(rx),cos(ry),sin(ry),cos(rz),sin(rz)
        # Orthogonal axes in camera space. Positive local z points away from the lens.
        pad=0 if mode==0 else (max(18,shadow*180) if mode!=2 else 5)
        self.draw(x,y,w,h,cx*e,cx*f,-dx,pad,b*dx*e-a*f,b*dx*f+a*e,b*cx,r,
                  mode,min(op,1),shadow,depth, *aux,*tint,soft)
    def sample(self,n):
        self.target(self.accRT,self.add)
        self.program('sampleFrame')
        self.bind(self.imgView)
        self.full(1/n)
    def finish(self):
        self.target(self.finalRT,None)
        self.program('outputFrame')
        self.bind(self.accView)
        self.full()
        self.call(33,(U,P,P),0,None,None)
        self.call(47,(P,P),self.reader,self.final)
        m=Mapping()
        check(com(self.ctx,14,I,(P,U,U,U,P),self.reader,0,1,0,ref(m)))
        try:
            if m.pitch==self.w*4:
                return c.string_at(m.data,m.pitch*self.h)
            return np.frombuffer(c.string_at(m.data,m.pitch*self.h),np.uint8).reshape(self.h,m.pitch)[:,:self.w*4].tobytes()
        finally:
            self.call(15,(P,U),self.reader,0)
