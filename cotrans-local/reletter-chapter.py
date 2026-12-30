"""Re-render local English and Korean pages using the previous Cotrans translations."""
import argparse
import asyncio
from contextlib import ExitStack
from copy import deepcopy
import fcntl
import json
from pathlib import Path
import re
import time

from PIL import Image
import numpy as np
import torch

from manga_translator import Config
from manga_translator.manga_translator import MangaTranslator
from manga_translator.translators.common import is_valuable_text


LANGUAGES = {"English": "ENG", "Korean": "KOR"}
RESULT = Path("/app/result")
SOURCE = Path("/app/server/desk/library/oshi-1")
TOTAL = 41


def load_translations(path):
    cached = {}
    language = None
    pairs = []
    for line in [*path.read_text(encoding="utf-8").splitlines(), ""]:
        row = re.fullmatch(r"\[manga-translator\.ClaudeTranslator\] (\d+): (.*?) => (.*)", line)
        if row and language and int(row[1]) == len(pairs):
            pairs.append((row[2], row[3]))
            continue
        if pairs:
            sources, translations = zip(*pairs)
            cached[(language, sources)] = translations
            pairs = []
        heading = re.fullmatch(r"\[manga-translator\.ClaudeTranslator\] Translating into (.+)", line)
        language = LANGUAGES.get(heading[1]) if heading else None
    return cached


class CachedTranslator(MangaTranslator):
    def __init__(self, cached):
        super().__init__({"kernel_size": 3})
        self.cached = cached
        self.next_page()

    def next_page(self):
        self.detection = None
        self.recognized_lines = None
        self.inpainted = None
        self.inpaint_mask = None

    async def _run_detection(self, config, ctx):
        if self.detection is None:
            result = await super()._run_detection(config, ctx)
            self.detection = deepcopy(result)
            return result
        return deepcopy(self.detection)

    async def _run_ocr(self, config, ctx):
        if self.recognized_lines is None:
            lines = await super()._run_ocr(config, ctx)
            self.recognized_lines = deepcopy(lines)
            return lines
        return deepcopy(self.recognized_lines)

    async def _run_inpainting(self, config, ctx):
        if self.inpainted is not None and np.array_equal(ctx.mask, self.inpaint_mask):
            return self.inpainted.copy()
        result = await super()._run_inpainting(config, ctx)
        self.inpainted, self.inpaint_mask = result.copy(), ctx.mask.copy()
        return result

    async def _dispatch_with_context(self, config, texts, ctx):
        language = config.translator.target_lang
        source = tuple(text for text in texts if is_valuable_text(text))
        if not source:
            return texts
        translations = self.cached.get((language, source))
        if translations is None:
            raise ValueError(f"No verified cached translation for {language} and {len(source)} text regions")
        translated = iter(translations)
        return [next(translated) if is_valuable_text(text) else text for text in texts]


def publish(folder, state, page):
    done = sum((folder / f"{n:03}.png").is_file() for n in range(TOTAL))
    temporary = folder / "status.tmp"
    temporary.write_text(json.dumps({
        "state": state, "page": page, "stage": "rendering" if state == "running" else state,
        "total": TOTAL, "done": done, "time": time.time(),
    }), encoding="utf-8")
    temporary.replace(folder / "status.json")


async def run(args):
    torch.set_num_threads(3)
    translator = CachedTranslator(load_translations(args.log))
    configs = {
        language: Config(**{
            "ocr": {"ocr": "mocr", "use_mocr_merge": True},
            "detector": {"detector": "ctd", "detection_size": 1536, "box_threshold": .7, "unclip_ratio": 2.3},
            "force_simple_sort": True,
            "render": {"direction": "horizontal", "font_color": "000000:FFFFFF"},
            "translator": {"translator": "claude", "target_lang": language,
                           "enable_post_translation_check": False, "no_text_lang_skip": True},
            "inpainter": {"inpainter": "lama_large", "inpainting_size": 1024},
            "mask_dilation_offset": 30,
        }) for language in args.languages
    }
    folders = {language: RESULT / f"oshi-1-{language.lower()}-fit" for language in args.languages}
    with ExitStack() as leases:
        for folder in folders.values():
            folder.mkdir(exist_ok=True)
            lock = leases.enter_context((folder / "batch.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for number in range(args.pages):
            translator.next_page()
            for language, folder in folders.items():
                name = f"{number:03}"
                dest = folder / f"{name}.png"
                if dest.is_file():
                    continue
                publish(folder, "running", number + 1)
                try:
                    with Image.open(SOURCE / f"{name}.webp") as raw:
                        context = await translator.translate(raw, configs[language], image_name=name)
                        if context.result is None or context.result.size != raw.size:
                            raise ValueError("Unexpected render dimensions")
                        temporary = dest.with_suffix(".tmp")
                        context.result.save(temporary, format="PNG")
                        temporary.replace(dest)
                except Exception:
                    publish(folder, "error", number + 1)
                    raise
                print(f"{language}: {number + 1}/{TOTAL}", flush=True)
        for folder in folders.values():
            publish(folder, "done" if args.pages == TOTAL else "sample", args.pages)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--pages", type=int, choices=range(1, TOTAL + 1), default=TOTAL)
    parser.add_argument("--languages", nargs="+", choices=("ENG", "KOR"), default=("ENG", "KOR"))
    asyncio.run(run(parser.parse_args()))
