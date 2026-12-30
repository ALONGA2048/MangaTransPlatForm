from PIL import Image, ImageDraw, ImageFont
from functools import lru_cache
import numpy as np
import math

@lru_cache(maxsize=60)
def font(size):
    face = ImageFont.truetype('/app/fonts/NotoSansTC-VF.ttf', size)
    face.set_variation_by_axes([460])
    return face

def draw_page(img, regions):
    page = Image.fromarray(img)
    draw = ImageDraw.Draw(page)
    for region in regions:
        x,y,right,bottom = map(int,region.xyxy)
        width,height = right-x, bottom-y
        text = ''.join(region.translation.split())
        if not text or min(width,height)<1:
            continue
        vertical = height > width or (height > .55*width and len(region.lines)>1)
        span, cross = (height,width) if vertical else (width,height)
        limit = max(12,round(page.width * (.031 if vertical else .044)))
        for size in range(limit,0,-1):
            advance = size + round(size*.04)
            capacity = max(1,span//advance)
            count = math.ceil(len(text)/capacity)
            gap = round(size*.16)
            thickness = size*count + gap*(count-1)
            if thickness <= cross and size<=span:
                break
        rows = math.ceil(len(text)/count)
        stroke = max(1, round(size*.067))
        for i,ch in enumerate(text):
            col,pos = divmod(i,rows)
            along = (pos-(rows-1)/2)*advance
            across = (col-(count-1)/2)*(size+gap)
            cx = (x+right)/2 + (-across if vertical else along)
            cy = (y+bottom)/2 + (along if vertical else across)
            if vertical:
                ch = ch.translate(str.maketrans('「」『』…','﹁﹂﹃﹄︙'))
            face = font(size)
            a,b,c,d = face.getbbox(ch)
            draw.text((round(cx-(a+c)/2),round(cy-(b+d)/2)),ch,font=face,
                      fill='black',stroke_width=stroke,stroke_fill='white')
    img[:] = np.asarray(page)
    return img
