"""A matching cover frame rendered with the same lens, lights and artwork."""
from PIL import Image
from pathlib import Path
from film import Film
from gpu import GPU
from design import INK
from sys import argv

def cover(width):
    g=GPU(width,width*9//16)
    f=Film(g)
    g.begin()
    g.backdrop(3.99,0,0,.71,.065,-.055)
    f.badge(210,319,148,shadow=.60)
    f.text('群伴',319,313,99,750)
    f.text('让 AI 更合群。',125,540,100,740,grad=1,track=-2)
    f.text('可按群定制的 QQ 群聊 AI 助手',135,680,38,490,'#425274',track=.1)
    f.page('group',1344,536,1117,(8,-20,5),1,1.72+(width/1920-1),1.9,.17)
    for i in range(3):
        f.detail(f'map{i}',1286+(1-i)*23,394+i*164,786,(7,-10,3),1,r=30,shadow=.80)
    g.sample(1)
    clip=Image.frombytes('RGBA',(g.w,g.h),g.finish()).convert('RGB')
    path=Path(__file__).resolve().parent
    dest=path/'群伴-宣传片封面.jpg' if width==3840 else path.parent/'.build'/'film'/'cover-preview.jpg'
    clip.save(dest,quality=96,subsampling=0)

if __name__=='__main__':cover(int(argv[1]) if len(argv)>1 else 3840)
