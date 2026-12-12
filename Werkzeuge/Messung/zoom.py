import sys
from PIL import Image
a=Image.open(sys.argv[1]); b=Image.open(sys.argv[2]); x0,y0,x1,y1=map(float,sys.argv[4:8])
w,h=a.size; box=(int(w*x0),int(h*y0),int(w*x1),int(h*y1))
ca=a.crop(box); cb=b.crop(box); o=Image.new('RGB',(ca.width,ca.height*2+10),'white'); o.paste(ca,(0,0)); o.paste(cb,(0,ca.height+10)); o.save(sys.argv[3],quality=90)
