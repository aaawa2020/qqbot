"""Mux the UHD picture with the mix and derive a shareable downsample from the same frames."""
import subprocess
from pathlib import Path
import imageio_ffmpeg
HERE=Path(__file__).resolve().parent
BUILD=HERE.parent/'.build'/'film'
def ff(*args):
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-y','-loglevel','error',*map(str,args)],check=True)

title='群伴 · 让 AI 更合群'
def dest(res):return HERE/f'群伴-让AI更合群-{res}.mp4'

if __name__=='__main__':
    flags=['-metadata','title='+title,'-metadata','comment=QQ 群聊 AI 助手 · 离线演示数据','-movflags','+faststart']
    ff('-i',BUILD/'picture-4k.mp4','-i',BUILD/'soundtrack.wav','-map','0:v:0','-map','1:a:0',
       '-c:v','copy','-bsf:v','h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1',
       '-c:a','aac','-b:a','320k','-af','volume=-1.1dB',*flags,dest('4K60'))
    ff('-i',dest('4K60'),'-vf','scale=1920:1080:flags=lanczos+accurate_rnd:in_color_matrix=bt709:out_color_matrix=bt709',
       '-c:v','libx264','-threads','8','-preset','fast','-crf','15','-g','120','-pix_fmt','yuv420p',
       '-x264-params','colorprim=bt709:transfer=bt709:colormatrix=bt709','-c:a','copy',*flags,dest('1080p60'))
    for res in ['4K60','1080p60']:
        print(dest(res).name,round(dest(res).stat().st_size/1e6,1),'MB')
