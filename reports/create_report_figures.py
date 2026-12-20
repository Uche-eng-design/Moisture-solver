from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import math

out=Path(__file__).resolve().parent/'assets'
out.mkdir(parents=True,exist_ok=True)
reg=Path(r'C:\Windows\Fonts\arial.ttf'); bold=Path(r'C:\Windows\Fonts\arialbd.ttf')
def f(n,b=False):
    try:return ImageFont.truetype(str(bold if b else reg),n)
    except OSError:return ImageFont.load_default()
def box(d,xy,title,sub=''):
    d.rounded_rectangle(xy, radius=15, fill='#F4F6F8', outline='#28323C', width=3)
    x0,y0,x1,y1=xy; lines=title.split('\n'); yy=(y0+y1)//2-20*len(lines)
    for s in lines:
        b=d.textbbox((0,0),s,font=f(22,True));d.text(((x0+x1-b[2]+b[0])/2,yy),s,font=f(22,True),fill='#111111');yy+=30
    if sub:
        b=d.textbbox((0,0),sub,font=f(16));d.text(((x0+x1-b[2]+b[0])/2,yy+2),sub,font=f(16),fill='#303840')
def arr(d,a,b,label=''):
    d.line([a,b],fill='#303840',width=4);ang=math.atan2(b[1]-a[1],b[0]-a[0]);L=15
    p=[b,(b[0]-L*math.cos(ang-.45),b[1]-L*math.sin(ang-.45)),(b[0]-L*math.cos(ang+.45),b[1]-L*math.sin(ang+.45))];d.polygon(p,fill='#303840')
    if label:d.text(((a[0]+b[0])//2,(a[1]+b[1])//2-24),label,font=f(15),fill='#202830')

im=Image.new('RGB',(1800,550),'white');d=ImageDraw.Draw(im);d.text((45,25),'CAST RESULT ACQUISITION AND WORKBENCH DATA PATH',font=f(29,True),fill='#111111')
bs=[(35,130,325,260),(395,130,685,260),(755,130,1045,260),(1115,130,1405,260),(1475,130,1765,260)]
labels=[('Inspire Cast 2024.1','completed thermal run'),('H3D result','availability unconfirmed'),('HyperView Tcl','active subcase; Temperature'),('Canonical CSV','units and physical time mapped'),('Moisture tools','research estimate')]
for b,l in zip(bs,labels):box(d,b,*l)
for i in range(4):arr(d,(bs[i][2]+5,195),(bs[i+1][0]-5,195))
box(d,(140,365,600,490),'Sensor histories','manual or imported point data')
box(d,(680,365,1140,490),'Cast 2025.1 API','run request and H3D inventory manifest')
box(d,(1220,365,1680,490),'Other result fields','inventory only in this route')
arr(d,(370,365),(870,265),'fallback');arr(d,(910,365),(895,265),'run control');arr(d,(1045,195),(1220,430),'not field extraction')
im.save(out/'cast_data_path.png',dpi=(240,240))

im=Image.new('RGB',(1800,650),'white');d=ImageDraw.Draw(im);d.text((45,25),'SIMPLIFIED 1D SAND COLUMN AND MODEL BOUNDARIES',font=f(29,True),fill='#111111')
d.rounded_rectangle((45,130,335,535),radius=15,fill='#F4F6F8',outline='#28323C',width=3)
d.text((85,190),'Casting-side',font=f(22,True),fill='#111111');d.text((75,235),'temperature history',font=f(17),fill='#111111');d.text((75,270),'plus contact resistance',font=f(17),fill='#111111')
for i in range(5):
    x=390+i*210;d.rectangle((x,235,x+165,420),fill=['#FFF0E8','#F9F0E6','#F1F1ED','#EAF0F2','#E5EFF4'][i],outline='#28323C',width=3)
    for j,t in enumerate([f'Sand cell {i+1}','temperature','liquid water','vapour inventory','phase equilibrium']):d.text((x+12,260+j*29),t,font=f(15,j==0),fill='#111111')
    if i<4:arr(d,(x+170,325),(x+205,325),'Darcy')
arr(d,(335,325),(385,325),'heat')
d.rounded_rectangle((1480,130,1755,535),radius=15,fill='#F4F6F8',outline='#28323C',width=3)
d.text((1550,190),'Exterior',font=f(22,True),fill='#111111');d.text((1510,235),'ambient RH outlet',font=f(17),fill='#111111');d.text((1510,275),'convection to',font=f(17),fill='#111111');d.text((1510,305),'outside temperature',font=f(17),fill='#111111')
arr(d,(1430,325),(1478,325),'vapour')
d.text((385,465),'Conduction + local liquid/vapour equilibrium + ideal-steam Darcy flow',font=f(19,True),fill='#111111')
d.text((385,495),'Dry-air mixture, capillary flow, bound water, detailed vents and metal feedback are omitted.',font=f(16),fill='#333333')
im.save(out/'one_d_model.png',dpi=(240,240))
print(*(str(p) for p in sorted(out.glob('*.png'))),sep='\n')
