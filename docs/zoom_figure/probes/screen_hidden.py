# Read-only sampling. Of the stained pixels in each well, how many sit on near-white DIC, where Screen shows almost nothing?
# DIC range: the tool's Auto rule on a sample (0.1 to 99.9 pct, zeros dropped). Stain pixel = blue plane above 1 percent of full range.
import numpy as np,tifffile,zarr
def win(path,x,y,w,h,plane=None):
    with tifffile.TiffFile(path,mode='r') as t:
        store=t.aszarr(key=0); z=zarr.open(store,mode='r')
        H_,W_=z.shape[:2]
        x0,y0=max(0,x),max(0,y); x1,y1=min(W_,x+w),min(H_,y+h)
        a=np.full((h,w),0,np.float32)
        if x1>x0 and y1>y0:
            r=np.asarray(z[y0:y1,x0:x1])
            if r.ndim==3: r=r[...,plane]
            a[y0-y:y0-y+r.shape[0],x0-x:x0-x+r.shape[1]]=r
        store.close()
    return a
def shape(p):
    with tifffile.TiffFile(p,mode='r') as t: return t.pages[0].shape
K=r"E:\Keyence Images"
E=r"E:\11_2_26 Date"
wells=[("P5 B1 (the crop Herb chose from)",E+r"\P5_10_27_26_B1_Actin_Positive_Control.tif",E+r"\P5_10_27_26_B1_Actin_PC_Hoechst.tif",(29,23)),
       ("P5 B2",E+r"\P5_10_27_26_B2_P21_PC_DIC.tif",E+r"\P5_10_27_26_B2_P21_PC_Hoechst.tif",(51,49)),
       ("P4 A1",K+r"\Passage 4 pHDFs\Well A1\P4_10_16_26_A1_DIC.tif",K+r"\Passage 4 pHDFs\Well A1\P4_10_16_26_A1_Hoechst.tif",(68,31)),
       ("P4 F1",K+r"\Passage 4 pHDFs\Well F1\P4_10_16_26_F1_DIC.tif",K+r"\Passage 4 pHDFs\Well F1\P4_10_16_26_F1_Hoechst.tif",(41,-3)),
       ("P9 A2",K+r"\Passage 9 pHDFs\Well A2\P9_10_16_26_A2_DIC.tif",K+r"\Passage 9 pHDFs\Well A2\P9_10_16_26_A2_Hoechst.tif",(41,48))]
print("well | DIC Auto approx | stained px sampled | on DIC >=0.9 | on DIC >=0.98 | median DIC under stain")
for name,D,H,(dx,dy) in wells:
    sd=shape(D)
    gs=[];ss=[]
    for gy in np.linspace(0,sd[0]-1024,7).astype(int):
        for gx in np.linspace(0,sd[1]-1024,7).astype(int):
            g=win(D,int(gx),int(gy),1024,1024)
            s=win(H,int(gx)-dx,int(gy)-dy,1024,1024,plane=2)
            gs.append(g[::2,::2].ravel());ss.append(s[::2,::2].ravel())
    g=np.concatenate(gs);s=np.concatenate(ss)
    nz=g[g>0]
    lo,hi=np.percentile(nz,[0.1,99.9])
    gn=np.clip((g-lo)/(hi-lo),0,1)
    m=s>655
    print(f"{name} | {lo:.0f} to {hi:.0f} | {int(m.sum())} | {100*(gn[m]>=0.9).mean():.1f}% | {100*(gn[m]>=0.98).mean():.1f}% | {np.median(gn[m]):.2f}")
