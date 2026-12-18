"""Run python promo/render.py --proof or python promo/render.py to render the motion master."""
from pathlib import Path
import sys, time, subprocess, argparse
import imageio_ffmpeg as ffmpeg
from PIL import Image
from gpu import GPU
from film import Film
BASE=Path(__file__).resolve().parent
BUILD=BASE.parent/'.build'/'film'
BUILD.mkdir(parents=True,exist_ok=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--proof',action='store_true')
    p.add_argument('--times',type=float,nargs='+')
    p.add_argument('--width',type=int,default=1920)
    p.add_argument('--shutter',type=int,default=4)
    p.add_argument('--start',type=float,default=0)
    p.add_argument('--end',type=float,default=28)
    p.add_argument('--out',default='picture.mp4')
    args=p.parse_args()
    w=args.width
    h=w*9//16
    film=Film(GPU(w,h))
    clock=time.perf_counter()
    if args.proof or args.times:
        for i,t in enumerate(args.times or [.32,1.35,2.58,4.02,5.4,7.5,9,10.82,12.2,13.91,15,16.9,18.65,21.49,23.89,26.89]):
            frame=Image.frombytes("RGBA",(w,h),film.frame(t,2)).convert('RGB')
            frame.save(BUILD/(f'p{t:05.2f}.png'),compress_level=2)
        print('Rendered',i+1,'frames',round(time.perf_counter()-clock,1),'s')
        return
    cmd=[ffmpeg.get_ffmpeg_exe(),'-nostdin','-y','-loglevel','error',
        '-f','rawvideo','-pix_fmt','rgba','-s',f'{w}x{h}','-r','60','-i','-',
        '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd,format=yuv420p',
        '-c:v','libx264','-threads','8','-preset','fast','-crf','15','-g','120',
        '-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-movflags','faststart',str(BUILD/args.out)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,bufsize=10**7)
    first,last=round(60*args.start),round(60*args.end)
    try:
        for i in range(first,last):
            t=i/60
            n=args.shutter
            if min(abs(t-u) for u in (0.4,2,5,8.5,11.5,14.5,17.8,22.5,25))<.49:
                n=min(9,n*2)
            proc.stdin.write(film.frame(t,n))
            if (i-first+1)%120==0:
                print(f'{i+1}/{last}  {(i-first+1)/(time.perf_counter()-clock):.1f} fps',flush=True)
    finally:
        proc.stdin.close()
        ret=proc.wait()
        if ret: raise RuntimeError(ret)
    print('Elapsed',round(time.perf_counter()-clock,1),'s')
if __name__=='__main__':main()
