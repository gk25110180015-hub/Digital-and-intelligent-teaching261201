"""Optional Azure Speech provider. Credentials remain in the process environment."""
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def ssml(text, voice, rate):
    if not re.fullmatch(r"[+-]?\d+%", rate):
        raise ValueError("Azure rate must be a signed percentage")
    speak=ET.Element("speak", {"xmlns":"http://www.w3.org/2001/10/synthesis", "version":"1.0", "xml:lang":"zh-CN"})
    named=ET.SubElement(speak,"voice",{"name":voice})
    prosody=ET.SubElement(named,"prosody",{"rate":rate})
    ET.SubElement(prosody,"bookmark",{"mark":"utterance-start"}).tail=text
    ET.SubElement(prosody,"bookmark",{"mark":"utterance-end"})
    return ET.tostring(speak,encoding="unicode")


def azure_config():
    key=os.environ.get("SPEECH_KEY") or os.environ.get("AZURE_SPEECH_KEY")
    region=os.environ.get("SPEECH_REGION") or os.environ.get("AZURE_SPEECH_REGION")
    if not key or not region:
        raise RuntimeError("Azure Speech requires SPEECH_KEY and SPEECH_REGION")
    packaged=Path(__file__).resolve().parents[1]/".tools/narration-azure"
    if packaged.is_dir() and str(packaged) not in sys.path:
        sys.path.append(str(packaged))
    try:
        import azure.cognitiveservices.speech as sdk
    except ImportError as exc:
        raise RuntimeError("Install azure-cognitiveservices-speech to enable the optional Azure backend") from exc
    return sdk,key,region


def synthesize_azure(folder, text, voice, rate):
    sdk,key,region=azure_config()
    cfg=sdk.SpeechConfig(subscription=key,region=region)
    cfg.set_speech_synthesis_output_format(sdk.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm)
    synth=sdk.SpeechSynthesizer(speech_config=cfg,audio_config=None)
    words,bookmarks=[],[]
    def on_word(e):
        if e.boundary_type == sdk.SpeechSynthesisBoundaryType.Word:
            start=e.audio_offset/10_000_000
            duration=e.duration.total_seconds()
            words.append(dict(type="WordBoundary", text=e.text, offset=e.audio_offset,
                              duration=round(duration*10_000_000), text_offset=e.text_offset,
                              word_length=e.word_length, start_s=start, end_s=start+duration))
    def on_bookmark(e):
        bookmarks.append(dict(mark=e.text, offset=e.audio_offset, time_s=e.audio_offset/10_000_000))
    synth.synthesis_word_boundary.connect(on_word)
    synth.bookmark_reached.connect(on_bookmark)
    result=synth.speak_ssml_async(ssml(text,voice,rate)).get()
    if result.reason != sdk.ResultReason.SynthesizingAudioCompleted:
        raise RuntimeError(f"Azure speech synthesis did not complete: {result.reason.name}")
    (folder/"speech.wav").write_bytes(result.audio_data)
    return words,bookmarks
