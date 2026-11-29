#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generate 104 clear Japanese kana audio files (gojuon_hyou/sounds/<kana>.mp3)
using edge-tts (ja-JP-NanamiNeural).
Uses Katakana input + slightly slower rate (-15%) for most sounds, and
comma/list context extraction for sounds prone to particle/question/devoicing
artifacts (い, え, ひ, だ, で, しゅ).
"""

import asyncio
import math
import os
import struct
import subprocess
import tempfile
import wave
import edge_tts

SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
VOICE = "ja-JP-NanamiNeural"
RATE = "-15%"

# 104音（清音46 + 濁音20 + 半濁音5 + 拗音33、促音「っ」なし）
KANA_LIST = [
    # 清音（46音）
    "あ", "い", "う", "え", "お",
    "か", "き", "く", "け", "こ",
    "さ", "し", "す", "せ", "そ",
    "た", "ち", "つ", "て", "と",
    "な", "に", "ぬ", "ね", "の",
    "は", "ひ", "ふ", "へ", "ほ",
    "ま", "み", "む", "め", "も",
    "や", "ゆ", "よ",
    "ら", "り", "る", "れ", "ろ",
    "わ", "を", "ん",
    # 濁音（20音）
    "が", "ぎ", "ぐ", "げ", "ご",
    "ざ", "じ", "ず", "ぜ", "ぞ",
    "だ", "ぢ", "づ", "で", "ど",
    "ば", "び", "ぶ", "べ", "ぼ",
    # 半濁音（5音）
    "ぱ", "ぴ", "ぷ", "ぺ", "ぽ",
    # 拗音（33音）
    "きゃ", "きゅ", "きょ",
    "しゃ", "しゅ", "しょ",
    "ちゃ", "ちゅ", "ちょ",
    "にゃ", "にゅ", "にょ",
    "ひゃ", "ひゅ", "ひょ",
    "みゃ", "みゅ", "みょ",
    "りゃ", "りゅ", "りょ",
    "ぎゃ", "ぎゅ", "ぎょ",
    "じゃ", "じゅ", "じょ",
    "びゃ", "びゅ", "びょ",
    "ぴゃ", "ぴゅ", "ぴょ",
]

# 単音読点により自然な平坦ピッチで発音させるもの
TTS_OVERRIDE = {
    "い": "い、",
    "ぢ": "ヂ",
    "づ": "ヅ",
    "を": "ヲ",
    "ん": "ン",
}

# 五十音並び等の発話リストから無音区間で切り出す音（語末上昇・無声化・口蓋化の抑制）
LIST_EXTRACTS = {
    "え": ("う、 え。", 1),
    "ひ": ("は、 ひ、 ふ。", 1),
    "だ": ("だ、 づ、 で。", 0),
    "で": ("だ、 づ、 で。", 2),
    "しゅ": ("しゃ、 しゅ、 しょ。", 1),
}


def to_katakana(text: str) -> str:
    return "".join(
        chr(ord(ch) + 0x60) if 0x3041 <= ord(ch) <= 0x3096 else ch
        for ch in text
    )


def find_mp3_frames(data: bytes):
    frames = []
    i = 0
    while i < len(data) - 4:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            b1, b2 = data[i + 1], data[i + 2]
            ver = (b1 >> 3) & 3
            layer = (b1 >> 1) & 3
            br_idx = (b2 >> 4) & 0xF
            sr_idx = (b2 >> 2) & 3
            pad = (b2 >> 1) & 1
            if ver == 2 and layer == 1 and br_idx == 6 and sr_idx == 1:
                flen = 144 + pad
                frames.append((i, i + flen))
                i += flen
                continue
        i += 1
    return frames


def slice_mp3_segment(src_mp3: str, seg_index: int, out_mp3: str):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        wpath = tf.name
    try:
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", src_mp3, wpath], check=True)
        with wave.open(wpath, "rb") as w:
            n = w.getnframes()
            sr = w.getframerate()
            samples = struct.unpack(f"<{n}h", w.readframes(n))
        step = sr // 100
        segs = []
        cur = []
        sil = 0
        for i in range(0, len(samples) - step, step):
            rms = math.sqrt(sum(x * x for x in samples[i : i + step]) / step)
            if rms > 220:
                cur.append(i)
                sil = 0
            else:
                sil += 1
                if cur and sil >= 8:
                    segs.append((cur[0], cur[-1]))
                    cur = []
        if cur:
            segs.append((cur[0], cur[-1]))
        a_samp, b_samp = segs[seg_index]
        a_sec = max(0.0, a_samp / sr - 0.096)
        b_sec = min(n / sr, (b_samp + step) / sr + 0.096)
        with open(src_mp3, "rb") as f:
            raw = f.read()
        frames = find_mp3_frames(raw)
        f0 = max(0, int(a_sec / 0.024))
        f1 = min(len(frames), int(math.ceil(b_sec / 0.024)))
        sliced = b"".join(raw[x:y] for x, y in frames[f0:f1])
        with open(out_mp3, "wb") as f:
            f.write(sliced)
    finally:
        if os.path.exists(wpath):
            os.remove(wpath)


async def synthesize(sem: asyncio.Semaphore, kana: str) -> bool:
    out_path = os.path.join(SOUNDS_DIR, f"{kana}.mp3")
    tts_text = TTS_OVERRIDE.get(kana, to_katakana(kana))
    async with sem:
        for attempt in range(3):
            try:
                comm = edge_tts.Communicate(tts_text, VOICE, rate=RATE)
                await comm.save(out_path)
                size = os.path.getsize(out_path)
                if size > 500:
                    print(f"[OK] {kana}.mp3 ({tts_text}, {size} bytes)")
                    return True
            except Exception as e:
                print(f"[RETRY {attempt + 1}] {kana}: {e}")
                await asyncio.sleep(1.0)
        print(f"[FAILED] {kana}")
        return False


async def synthesize_list_extracts():
    by_phrase = {}
    for kana, (phrase, idx) in LIST_EXTRACTS.items():
        by_phrase.setdefault(phrase, []).append((kana, idx))

    with tempfile.TemporaryDirectory() as tmpdir:
        for p_idx, (phrase, items) in enumerate(by_phrase.items()):
            src_mp3 = os.path.join(tmpdir, f"phrase_{p_idx}.mp3")
            comm = edge_tts.Communicate(phrase, VOICE, rate=RATE)
            await comm.save(src_mp3)
            for kana, seg_idx in items:
                out_path = os.path.join(SOUNDS_DIR, f"{kana}.mp3")
                slice_mp3_segment(src_mp3, seg_idx, out_path)
                print(f"[OK-SLICE] {kana}.mp3 (from '{phrase}' seg {seg_idx}, {os.path.getsize(out_path)} bytes)")


async def main():
    os.makedirs(SOUNDS_DIR, exist_ok=True)
    sem = asyncio.Semaphore(5)
    direct_kanas = [k for k in KANA_LIST if k not in LIST_EXTRACTS]
    results = await asyncio.gather(*(synthesize(sem, k) for k in direct_kanas))
    await synthesize_list_extracts()
    ok_count = sum(1 for r in results if r) + len(LIST_EXTRACTS)
    print(f"Completed: {ok_count}/{len(KANA_LIST)} files generated in {SOUNDS_DIR}")
    if ok_count != len(KANA_LIST):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
