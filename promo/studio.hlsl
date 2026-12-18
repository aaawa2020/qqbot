// Camera, glass, diffraction ribbons and shutter resolve. Coordinates in 1080p units.
cbuffer Params : register(b0) {
 float4 screen;  // width, height, time, night mix
 float4 pose;    // centre, dimensions
 float4 ax;      // right vector, shadow padding
 float4 ay;      // down vector, corner radius
 float4 style;   // material, opacity, shadow scale, bevel
 float4 anim;
 float4 tint;
 float4 extra;
};
Texture2D<float4> art : register(t0);
SamplerState filtered : register(s0);
struct Vtx {
 float4 pos: SV_POSITION;
 float2 xy: TEXCOORD0;
};

Vtx vs(uint id : SV_VertexID) {
 Vtx op;
 float2 v=float2(id&1,id>>1)*2-1;
 float2 xy=v*(pose.zw*.5+ax.w);
 float3 offset=xy.x*ax.xyz+xy.y*ay.xyz;
 float div=1+offset.z/2480.;
 float2 ndc=((pose.xy-float2(960,540))*div+offset.xy)/float2(960,-540);
 op.pos=float4(ndc,.5*div,div);
 op.xy=xy;
 return op;
}

float2 rot(float2 p,float a) {
 float s,c; sincos(a,s,c); return float2(c*p.x-s*p.y,s*p.x+c*p.y);
}
float box(float2 p,float2 b,float r) {
 float2 d=abs(p)-b+r;
 return length(max(0,d))+min(0,max(d.x,d.y))-r;
}
float bell(float x){return exp2(-x*x);}
float3 spectrum(float t) {
 return .5+.5*cos(6.283185*(t+float3(.08,.41,.71)));
}
float3 fold(float3 col, float2 p, float d, float width, float seed, float mixAmt, float night) {
 // Translucent curled strips. Each has a different tangent, fringe width and rake of light.
 float v=d/width;
 float inside=smoothstep(-.004,.004,v);
 float a=sin(4*p.x+seed+1.8*v);
 float3 hue=lerp(float3(.20,.14,.96),float3(.03,.73,.97),.5+.5*a);
 hue=lerp(hue,float3(.72,.46,1),.45*bell(a+.58));
 float3 body=lerp(hue*.86+.13,hue*.48,night);
 float glow=exp2(-abs(v)*9);
 float3 edge=lerp(hue,float3(1,1,1),.49+.46*sin(seed+4.1*p.x+.4));
 float caustic=bell((v-.19-.16*a)*8)*.37+bell((v-.075)*45)*.20;
 float fade=exp2(-max(0,v)*2.35);
 float rim=bell(v*90)*.86+bell((v-.035)*180)*.42;
 float hair=pow(abs(cos(v*104.-2.*p.x)),18)*exp2(-abs(v)*5)*.11;
 float3 light=lerp(body,edge,saturate(caustic*1.8+rim));
 col=lerp(col,light, mixAmt*saturate(inside*fade*(.80+caustic)+glow*.18+rim*.65));
 col+=mixAmt*(hue*glow*.23*night+edge*(hair+.3*rim+.28*caustic)*(.53+.47*night));
 return col;
}
float4 sky(Vtx f):SV_TARGET {
 float2 p=f.xy/1080.;
 float t=screen.z, k=screen.w;
 float spin=anim.w;
 float2 q=rot(p,spin);
 q.x+=.055*sin(.64*t);
 q.y+=.035*cos(.69*t);
 float3 light=float3(.965,.974,.997);
 light-=float3(.23,.165,.027)*saturate(.32+q.y*.83+.16*sin(3*q.x+.38*t));
 light+=float3(.095,.07,.02)*bell(length((p+float2(.13,.11))*1.95));
 float3 dark=float3(.012,.018,.059);
 dark+=float3(.043,.074,.25)*bell(length((q-float2(.2,.45))*1.92));
 dark+=float3(.067,.029,.14)*bell(length((q+float2(.86,.23))*2.50));
 float3 color=lerp(light,dark,k);
 float side=anim.y;
 float x=q.x;
 float y=q.y;
 float A=.42+anim.z+.15*sin(3.6*x+t*.41)+.16*cos(2*x-.23*t)-.38*x*x;
 float B=.51+anim.z+.11*sin(5.1*x+.40*t+.8)-.19*x-.42*x*x;
 float C=.61+anim.z+.21*sin(3*x+.54*t+3.5)+.25*x-.5*x*x;
 float vx=smoothstep(-.12,.75,length(q*float2(.95,1.2)));
 float weight=(.45+.55*vx)*saturate(1.07+side*x*1.35);
 color=fold(color,q, y-A,.55,1+t*.4,weight*.93,k);
 color=fold(color,q, y-B,.40,3.5+t*.56,weight*.92,k);
 color=fold(color,-q,-y-C,.57,-2+t*.53,weight*.77,k);
 color=fold(color,-q,-y-C-.055+.085*sin(4*x+t*.37),.50,2+t*.46,weight*.68,k);
 color*=1-.77*smoothstep(22.02,22.70,t)*(1-smoothstep(24.4,25.18,t))*bell((p.y+.375)*10.)*bell(p.x*1.75);
 color+=float3(.65,.85,1)*anim.x*(.35+.65*bell(length(p)*1.8));
 return float4(saturate(color),1);
}

float4 layer(Vtx f):SV_TARGET {
 float2 p=f.xy, b=pose.zw*.5, uv=p/pose.zw+.5;
 float t=screen.z, night=screen.w;
 float unit=max(.54,length(float2(ddx(p.x),ddy(p.x))));
 float opacity=style.y;
 float4 pic;
 if (style.x==2) { // Title masks, with directional colour and light travel
   pic=art.SampleBias(filtered,uv,extra.x-.46);
   float3 ink=tint.rgb;
   if(anim.x>0) {
     float s=saturate(uv.x*.94+.07+.09*sin(4*uv.y-2*t+uv.x*5));
     float3 g=lerp(float3(.21,.26,.93),float3(.02,.54,.91),s);
     g=lerp(g,float3(.00,.71,.69),smoothstep(.60,1.0,s));
     float3 h=lerp(float3(.56,.63,1),float3(.3,1,.89),s);
     ink=lerp(g,h,anim.y);
     ink+=.11*bell((uv.x-anim.z+.06*uv.y)*7.);
   }
   if(anim.x<0) ink=pic.rgb;
   opacity*=smoothstep(-.012,.01,anim.w-uv.x);
   return float4(ink,opacity*pic.a);
 }
 float rr=min(ay.w,min(b.x,b.y));
 float sd=box(p,b,rr);
 float aa=1.-smoothstep(-unit*.65,unit*.65,sd);
 float k=style.z, bevel=style.w;
 float2 offset=float2(-9.,46.)*k;
 float d1=max(0,box(p-offset,b,rr));
 float d2=max(0,box(p-offset*.34,b,rr));
 float shadow=(exp2(-d1*d1/(4400*k*k+.01))*.178+exp2(-d2*d2/(365*k*k+.01))*.105)*min(k*2,1.);
 shadow*=1.-.14*night;
 float3 shadowCol=lerp(float3(.06,.17,.45),float3(.002,.004,.037),night);
 float3 col;
 float3 norm=cross(ax.xyz,ay.xyz);
 float2 tilt=float2(norm.x,norm.y);
 float shine=sin(t*1.17+uv.x*4+uv.y*2.+norm.y*3);
 float3 rainbow=spectrum(uv.y*.52+uv.x*.36+norm.x+.035*t);
 float2 thick=(float2(1,6)+tilt*19)*bevel;
 float back=box(p-thick,b,rr);
 float backAA=(1.-smoothstep(-.75*unit,.75*unit,back))*saturate(2*bevel);
 float3 rim=lerp(float3(.44,.53,.76),float3(.93,.96,1),.50+.48*shine)+rainbow*.085;
 rim*=.82+.15*cos(back*1.1)+.09*sin((p.x+p.y)*.04);
 if(style.x==3){ // enamel badge; icon geometry follows theme.logo
    float2 st=p/pose.zw*96+48;
    float3 enamel=lerp(float3(.145,.208,.82),float3(.28,.44,1),saturate(.75-uv.y*.85+uv.x*.39));
    float dist=box(st-float2(48,44.5),float2(32,24.5),18);
    float tail=max(max(28-st.x,st.x-50),max(61-st.y,st.y-80+(st.x-28)*.75));
    float up=unit*96/pose.z;
    float speech=1-smoothstep(-up*.64,up*.64,min(dist,tail));
    float3 white=lerp(float3(.87,.92,1),float3(1,1,1),saturate(1.23-uv.y));
    col=lerp(enamel,white,speech*anim.w);
    [unroll] for(int j=0;j<3;j++){
        float h=anim[j];
        float d=box(st-float2(34.5+j*14,44),float2(3.5,h*.5),3.48);
        float3 bar=(j==2)?float3(.02,.78,.67):float3(.21,.315,.925);
        col=lerp(col,bar,(1-smoothstep(-.6*up,.6*up,d))*anim.w);
    }
    col+=float3(.15,.20,.25)*bell((uv.x*.8+uv.y*.65-.42+.17*sin(t*3))*5)*(.88-.73*speech);
    col+=.26*exp2(-abs(sd)*28/max(1,b.x));
    col+=.30*bell((sd+2)*.9)*(.50+.48*shine);
    rim=lerp(float3(.075,.15,.68),float3(.28,.56,1),.5+.5*shine)+rainbow*.09;
 } else if(style.x==4){ // luminous glass lozenge
    float edgeDist=max(0.,-sd)/b.x;
    col=lerp(tint.rgb,tint.rgb*.64,uv.x*.68+uv.y*.24);
    col+=.42*bell((uv.x-.24)*5)*(.85+.15*shine);
    col+=float3(.19,.22,.28)*bell((uv.y+.10*uv.x-anim.x)*7);
    col+=.44*exp2(-edgeDist*12)+rainbow*.13;
    shadowCol=tint.rgb;
    shadow*=1.25;
    rim=tint.rgb*.75+.12;
 } else {
    pic=art.SampleBias(filtered,uv,extra.x-.43);
    col=pic.rgb*tint.rgb;
    col=lerp(col,float3(.86,.91,1),anim.x);
    float glaze=bell((.73*uv.x+.34*uv.y-anim.y)*7.5);
    col+=float3(.09,.10,.12)*glaze*saturate(bevel);
    float edge=exp2(-abs(sd)*.27/max(.1,bevel));
    col=lerp(col,lerp(.67+.31*rainbow,float3(1,1,1),.6+.4*shine),edge*min(bevel,1.));
    col+=bell((sd+1.65)/1.15)*.18*saturate(bevel);
 }
 float a=aa+(1-aa)*backAA;
 col=lerp(rim,col,aa/max(.001,a));
 float combined=a+(1-a)*shadow;
 col=lerp(shadowCol,col,a/max(combined,.001));
 return float4(col,opacity*combined);
}
float4 sampleFrame(Vtx f):SV_TARGET {
 return art.Load(int3(f.pos.xy,0))*anim.x; // shutter accumulation
}
float4 outputFrame(Vtx f):SV_TARGET {
 float3 c=art.Load(int3(f.pos.xy,0)).rgb;
 float z=frac(52.982*frac(dot(floor(f.pos.xy),float2(.06711056,.00583715))))-.5;
 return float4(saturate(c+z*.006),1);
}
