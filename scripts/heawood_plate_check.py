"""Second reading of Heawood's Fig. 18 (1890): find the lines on the scanned plate and
list which regions they separate, then compare with the book's transcription.

    pip install opencv-python-headless scipy
    python scripts/heawood_plate_check.py plate.jpg experiments/investigations/p06-kempe/heawood-fig18.json

plate.jpg is this 1600-pixel crop of the Goettingen scan:
https://images.sub.uni-goettingen.de/iiif/image/gdz:PPN600494829_0024:00000405/pct:72,33,28,36/1600,/0/default.jpg

Written by an AI after the transcription. The points that name the regions were placed by
eye, so this tests the boundaries, not the region names. It is not a person's inspection.
"""

# ruff: noqa: E501, E702
import json
import sys
from collections import Counter

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

img=cv2.imread(sys.argv[1]); g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
d=json.load(open(sys.argv[2],encoding='utf-8'))
# seeds (x, y) placed by eye at blank points inside each region of the 1600-px crop
S={'Gout':(980,250),'Bout':(320,1250),'Yout':(760,1650),'Y1':(800,400),'B1':(560,300),'R1':(660,440),'G1':(470,530),
 'Y2':(640,540),'G2':(780,520),'R2':(370,700),'B2':(490,680),'R3':(660,660),'B3':(890,640),'Y3':(460,880),'X':(690,800),
 'R4':(850,890),'G3':(660,920),'B4':(800,1100),'G4':(930,1200),'Y4':(490,1200),'R5':(670,1150),'G5':(620,1310),
 'Y5':(770,1280),'R6':(510,1430),'B5':(700,1440),'outside':(1300,900)}
res={}
bg=cv2.medianBlur(g,101); dark=cv2.subtract(bg,g)
for th in (28, 34):  # above about 40 faint stretches of line are lost and regions merge
    line=(dark>th).astype(np.uint8)
    # drop printed letters: small components not joined to the network of lines
    n,lab,st,_=cv2.connectedComponentsWithStats(line,connectivity=8)
    keep=np.zeros_like(line)
    for i in range(1,n):
        if st[i,2]>250 or st[i,3]>250: keep[lab==i]=1
    keep=cv2.morphologyEx(keep,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
    n2,reg=cv2.connectedComponents(1-keep,connectivity=4)
    ids={k:int(reg[y,x]) for k,(x,y) in S.items()}
    if 0 in ids.values() or len(set(ids.values()))!=len(ids):
        print(th,'regions merged or seed on a line',[k for k,c in ids.items() if list(ids.values()).count(c)>1 or c==0]); continue
    mk=np.zeros(g.shape,np.int32)
    for k,(i,c) in zip(S,enumerate(ids.values(),1)): mk[reg==c]=i
    # give every line pixel to its nearest region, so that neighbours meet
    iy,ix=distance_transform_edt(mk==0,return_distances=False,return_indices=True)
    full=mk[iy,ix]; names=[None]+list(S); C=Counter()
    for a_,b_ in ((full[:,:-1],full[:,1:]),(full[:-1],full[1:])):
        m=a_!=b_
        for p,q in zip(a_[m],b_[m]): C[tuple(sorted((names[p],names[q])))]+=1
    res[th]=C
want={tuple(sorted((e['a'],e['b']))) for e in d['adjacent']}
for th,C in res.items():
    inner={k:v for k,v in C.items() if 'outside' not in k}
    got={k for k,v in inner.items() if v>=12}
    print(f'threshold {th}: {len(got)} shared boundaries; missing from scan {sorted(want-got)}; extra in scan {sorted((k,inner[k]) for k in got-want)}')
    print('   B3-Gout length px:',inner.get(('B3','Gout')),' five shortest:',sorted(((v,k) for k,v in inner.items()))[:6])
same = bool(res) and all({k for k, v in C.items() if 'outside' not in k and v >= 12} == want for C in res.values())
print('same list' if same else 'lists differ')
sys.exit(0 if same else 1)
