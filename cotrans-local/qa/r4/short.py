"""Experimental prompt variants. Import only inside the offline trial harness."""
import re

def prompt(mode, src, i, notes):
    if mode == 'native':
        terms = re.findall(r'([ァ-ヶー]+)[＝=]([一-龥]+)',notes)
        gloss = '参考下面的翻译：\n'+''.join(f'{a} 翻译成 {b}\n' for a,b in terms) if terms else ''
        return gloss+'将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n'+src[i]
    if mode != 'adjacent':
        raise ValueError(mode)
    context = [notes] if notes else []
    if i: context.append('上句：'+src[i-1])
    if i+1<len(src): context.append('下句：'+src[i+1])
    return ('【背景信息】\n'+'\n'.join(context)
            +'\n请结合背景信息将以下文本翻译为繁体中文。\n【待翻译文本】\n'+src[i])

async def translate(client, mode, src, notes, out, base):
    for i,s in enumerate(src):
        if not s.strip() or '�' in s or '□' in s: continue
        if s.strip() in base.SOUNDS:
            out[i]=base.SOUNDS[s.strip()]
            continue
        r=await client.post('/v1/chat/completions',json=dict(model='hymt',temperature=0,
             max_tokens=min(3072,128+3*len(s)),messages=[dict(role='user',content=prompt(mode,src,i,notes))]))
        r.raise_for_status()
        choice=r.json()['choices'][0]
        raw=choice['message']['content'].strip()
        if not raw or choice['finish_reason']!='stop':raise ValueError('incomplete result')
        out[i]=base._checked(s,raw,'台灣繁體中文')
    return out
