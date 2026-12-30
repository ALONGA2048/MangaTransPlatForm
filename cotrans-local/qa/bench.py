import asyncio, json, time, sys, pathlib, types
root=pathlib.Path(__file__).parent
cases={
"request":["それが私のお願い","今度は貴方のなりたい貴方になって","生きて","ルナ．．．"],
"class":["今日から教室で鶏の悪魔を飼う事になった！","はい自己紹介！","おおしょう．．．","代望と衝撃の第二部連載開始！！","あああんんっ．．．","ボクの名前はコケピーだコケ！","同盟生はチャン！？","みんなと友達になりたいコケよー！"],
"subject":["鍵、持ってきた？","ごめん、机に置いてきた。"],
"question":["今さら逃げろって？","仲間を置いて行けるかよ！"],
"polite":["部長、少々お待ちいただけますか。","すぐにお持ちします。"],
"reference":["ユイの傘、見なかった？","青いの？","それならユイに返したよ。"],
"sound":["ドキドキ","ガチャッ","しーっ！"],
"noise":["あ�た…","□□□","じゅうまつー","第１２話"],
"sample":[b['text']['ja'] for b in json.loads((root/'Test_01.HyMT.json').read_text(encoding='utf-8-sig'))['boxes']]}
cases.update({
"hold1":["もう食べた？","ううん、まだ。","じゃ、半分こしよう。"],
"hold2":["先生、こちらにお掛けください。","私が黙ってるとでも思ったのか？"],
"hold3":["ミオに渡した手紙は？","あれ？","ミオがまだ持ってるよ。","バタン！","わ�し…"]})
cases.update({
"blindA":["先に帰ったの？","ううん、まだ図書室にいるよ。","迎えに行こうか。"],
"blindB":["お客様、こちらへどうぞ。","えっ、私が？","ほかに誰がいるんだよ！"],
"blindC":["ナツに借りた本、返した？","あれなら昨日ナツに返したよ。","ゴトッ","ま�て！"]})
async def main():
    path=root/'baseline.py' if sys.argv[1]=='baseline' else pathlib.Path('/app/manga_translator/translators/hymt_local.py')
    mod=types.ModuleType('qa')
    exec(path.read_text().replace('from .common import CommonTranslator, VALID_LANGUAGES','CommonTranslator=object; VALID_LANGUAGES={}'),mod.__dict__)
    for name,src in cases.items():
        if len(sys.argv)>2 and name not in sys.argv[2:]: continue
        start=time.perf_counter()
        translator=mod.HyMTTranslator()
        if name=='sample': translator.uncertain={src[0]}  # logged probability 0.4831
        out=await translator._translate('auto','Chinese (Traditional)',src)
        assert len(out)==len(src) and all(out)
        print(json.dumps(dict(case=name,seconds=round(time.perf_counter()-start,2),src=src,out=out),ensure_ascii=False),flush=True)
asyncio.run(main())
