using System;
using System.IO;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
class ModelCover {
 const int W=1280,H=2176;
 static double[] dep=new double[W*H];
 static int[] rgb=new int[W*H];
 static int Main(string[] args){
  try{Run(args[0],Array.IndexOf(args,"--parts")>=0,args.Length>=3 && args[1]=="--color"?args[2]:null);return 0;}catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}
 }
 static double Half(int x){
  int e=(x>>10)&31;
  if(e==31)return 0;
  return ((x&32768)==0?1:-1)*((x&1023)+(e==0?0:1024))*Math.Pow(2,Math.Max(1,e)-25);
 }
 static void Run(string dir,bool parts,string color){
  string pf=Path.Combine(dir,"Position.buf"), ix=Path.Combine(dir,"Index.buf");
  long np=new FileInfo(pf).Length, ni=new FileInfo(ix).Length;
  if(np%12!=0||np>24000000||ni%12!=0||ni>48000000)throw new Exception("size");
  float[] v=new float[np/4]; int[] ids=new int[ni/4];
  Buffer.BlockCopy(File.ReadAllBytes(pf),0,v,0,(int)np);
  Buffer.BlockCopy(File.ReadAllBytes(ix),0,ids,0,(int)ni);
  bool[] use=new bool[ids.Length/3];
  int[] sides=new int[193];
  byte[] mat=new byte[use.Length];byte[][] maps=new byte[193][];
  float[] glass=null;
  double[] uv=null;
  if(color!=null){
   string tex=Path.Combine(dir,"TexCoord.buf");
   if(new FileInfo(tex).Length!=np/12*16)throw new Exception("uv");
   byte[] raw=File.ReadAllBytes(tex);uv=new double[np/4];
   for(int j=0;j<raw.Length;j+=16){
    uv[j/16*3]=Half(BitConverter.ToUInt16(raw,j));uv[j/16*3+1]=Half(BitConverter.ToUInt16(raw,j+2));
   }
  }
  string line;
  while((line=Console.ReadLine())!=null){
   string[] p=line.Split(' ');int first=int.Parse(p[0]),n=int.Parse(p[1]);
   if(first<0||first%3!=0||n<=0||n%3!=0||first>ids.Length-n)throw new Exception("range");
   byte index=color==null?(byte)0:byte.Parse(p[2]);
   if(index>=maps.Length)throw new Exception("material");
   if(index>0 && maps[index]==null){
    string file=Path.Combine(color,index+".rgba");
    byte[] pixels;
    using(BinaryReader reader=new BinaryReader(File.OpenRead(file))){
     long length=reader.BaseStream.Length-1;
     if(length<64||length>16777216)throw new Exception("size");
     int clip=reader.ReadByte();
     pixels=reader.ReadBytes((int)length);
     for(int q=0;q<pixels.Length-3;q+=4){
      int alpha=pixels[q+3];
      bool cut=clip>0 && alpha==0 && pixels[q]<14 && pixels[q+1]<14 && pixels[q+2]<14;
      if(clip==2 && alpha>30 && alpha<190 && (pixels[q]|pixels[q+1]|pixels[q+2])==0)cut=true;
      pixels[q+3]=cut?(byte)0:(byte)255;
     }
    }
    int side=(int)Math.Sqrt(pixels.Length/4);
    if(side<4||side>2048||(side&(side-1))!=0||pixels.Length!=side*side*4)throw new Exception("map");
    sides[index]=side;
    maps[index]=pixels;
   }
   if(color!=null && p.Length==4 && p[3]=="lens"){
    if(glass==null)glass=new float[W*H];
    index=255;
   }
   for(int i=first/3;i<(first+n)/3;i++){use[i]=true;mat[i]=index;}
  }
  double lo=1e6,hi=-1e6,left=1e6,right=-1e6;
  for(int i=0;i<ids.Length;i++)if(use[i/3]){
   int j=checked(ids[i]*3);
   if(!(Math.Abs(v[j])<500&&Math.Abs(v[j+1])<500&&Math.Abs(v[j+2])<500))throw new Exception("vertex");
   lo=Math.Min(lo,v[j+2]);hi=Math.Max(hi,v[j+2]);left=Math.Min(left,v[j]);right=Math.Max(right,v[j]);
  }
  if(hi-lo<2||hi-lo>480||right-left<2||right-left>600)throw new Exception("bounds");
  if(!parts && (hi-lo<80||hi-lo>260||right-left<18||right-left>hi-lo*1.35))throw new Exception("partial");
  double scale=Math.Min((H-66)/(hi-lo),(W-40)/(right-left));
  for(int i=0;i<v.Length;i+=3){
   v[i]=(float)(W*.5-(v[i]-(left+right)*.5)*scale);
   v[i+1]=(float)(v[i+1]*scale);
   v[i+2]=(float)(H*.5-(v[i+2]-(hi+lo)*.5)*scale);
  }
  for(int i=0;i<dep.Length;i++)dep[i]=-100000;
  long work=0;
  for(int t=0;t<use.Length;t++)if(use[t]){
   int a=ids[3*t]*3,b=ids[3*t+1]*3,c=ids[3*t+2]*3;
   double x=v[a],y=v[a+2],z=v[a+1],bx=v[b]-x,by=v[b+2]-y,cx=v[c]-x,cy=v[c+2]-y;
   double det=bx*cy-cx*by;
   if(Math.Abs(det)<.001)continue;
   int x0=(int)Math.Ceiling(x+Math.Min(0,Math.Min(bx,cx))),x1=(int)(x+Math.Max(0,Math.Max(bx,cx)));
   int y0=(int)Math.Ceiling(y+Math.Min(0,Math.Min(by,cy))),y1=(int)(y+Math.Max(0,Math.Max(by,cy)));
   work+=(x1-x0+1)*(y1-y0+1);
   if(work>550000000)throw new Exception("limit");
   for(int j=y0;j<=y1;j++)for(int k=x0;k<=x1;k++){
    double u=((k-x)*cy-(j-y)*cx)/det,w=((j-y)*bx-(k-x)*by)/det;
    if(u<-.00001||w<-.00001||u+w>1.00001)continue;
    int pos=j*W+k;double d=z+u*(v[b+1]-z)+w*(v[c+1]-z);
    if(mat[t]==255){
     glass[pos]=Math.Max(glass[pos],(float)(d+100000));
     continue;
    }
    if(d>dep[pos]){
     int paint=0;
     byte[] map=maps[mat[t]];
     if(map!=null){
      double tx=uv[a]+u*(uv[b]-uv[a])+w*(uv[c]-uv[a]);
      double ty=uv[a+1]+u*(uv[b+1]-uv[a+1])+w*(uv[c+1]-uv[a+1]);
      paint=1+Sample(map,sides[mat[t]],tx,ty);
      if(paint==0)continue;
     }
     dep[pos]=d;rgb[pos]=paint;
    }
   }
  }
  int count=0;int[] dirs={1,-1,W,-W,W-1,W+1,-W+1,-W-1};
  for(int y=1;y<H-1;y++)for(int x=1;x<W-1;x++){
   int i=y*W+x;double d=dep[i];if(d< -90000)continue;
   count++;
   double dx=Slope(i,1),dy=Slope(i,W),norm=Math.Sqrt(1+dx*dx+dy*dy);
   double light=(.53*dx+.64*dy+.56)/norm, rim=1-1/norm,ao=0;
   foreach(int step in dirs){
    double shade=0;
    for(int r=2;r<=32;r*=2){
     int q=i+step*r;if(q<0||q>=dep.Length||Math.Abs(q%W-x)>r)continue;
     double h=dep[q]-d;
     if(h>0&&h<100)shade=Math.Max(shade,h/(r+h));
    }
    ao+=shade;
   }
   double l=Math.Max(.13,Math.Min(1,.70+.28*light+.16*rim-.084*ao));
   int red=(int)(242*l+10*light),green=(int)(227*l+8),blue=(int)(206*l+38);
   if(rgb[i]!=0){
    int value=rgb[i]-1;double factor=.28+.82*l;
    red=Math.Min(255,(int)((value>>16)*factor+4));
    green=Math.Min(255,(int)(((value>>8)&255)*factor+4));
    blue=Math.Min(255,(int)((value&255)*factor+5));
   }
   if(glass!=null && glass[i]>d+100000){
    red=(int)(red*.88+22);green=(int)(green*.88+25);blue=(int)(blue*.88+30);
   }
   rgb[i]=unchecked((int)0xff000000)|(red<<16)|(green<<8)|blue;
  }
  if(count<W*H/20)throw new Exception("empty");
  int gap=0,lastVisible=-1;
  for(int y=0;y<H;y++){
   int width=0;
   for(int x=0;x<W;x++)if(rgb[y*W+x]!=0)width++;
   if(width>=5){
    if(!parts && lastVisible>=0 && gap>14)throw new Exception("incomplete");
    lastVisible=y;gap=0;
   }else gap++;
  }
  using(Bitmap bmp=new Bitmap(W,H,PixelFormat.Format32bppArgb)){
   BitmapData b=bmp.LockBits(new Rectangle(0,0,W,H),ImageLockMode.WriteOnly,bmp.PixelFormat);
   Marshal.Copy(rgb,0,b.Scan0,rgb.Length);bmp.UnlockBits(b);
   using(MemoryStream stream=new MemoryStream()){
    bmp.Save(stream,ImageFormat.Png);stream.WriteTo(Console.OpenStandardOutput());
   }
  }
 }
 static int Sample(byte[] map,int side,double u,double v){
  double x=u*side-.5,y=v*side-.5;
  int i=(int)Math.Floor(x),j=(int)Math.Floor(y);
  double fx=x-i,fy=y-j;
  int mask=side-1;
  int a=4*(i&mask),b=4*((i+1)&mask),c=4*side*(j&mask),d=4*side*((j+1)&mask);
  // Only clipped texels are flagged by the material decoder. Game alpha
  // is often a lighting or effect parameter, not ordinary transparency.
  if(map[(fx<.5?a:b)+(fy<.5?c:d)+3]==0)return -1;
  int color=0;
  for(int k=0;k<3;k++){
   double top=map[a+c+k]*(1-fx)+map[b+c+k]*fx;
   double bottom=map[a+d+k]*(1-fx)+map[b+d+k]*fx;
   color=(color<<8)|(int)(top*(1-fy)+bottom*fy+.5);
  }
  return color;
 }
 static double Slope(int i,int step){
  double a=dep[i]-dep[i-step],b=dep[i+step]-dep[i];
  return Math.Abs(a-b)<2?(a+b)*.5:Math.Abs(a)<Math.Abs(b)?a:b;
 }
}
