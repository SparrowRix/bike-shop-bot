"""Videodan bitta mahsulot lavhasini kesib olish."""

from pathlib import Path

import av


def cut_clip(source: Path, target: Path, start: float, end: float) -> dict[str, int]:
    """Lavhani sifatini o'zgartirmasdan ko'chiradi. Eni, bo'yi va uzunligini qaytaradi.

    Video faqat tayanch kadrdan boshlana oladi, shuning uchun boshlanish eng yaqin tayanch kadrga suriladi.
    """
    with av.open(str(source)) as container:
        video = container.streams.video[0]
        keys = [float(p.pts * p.time_base) for p in container.demux(video) if p.is_keyframe and p.pts is not None]
        start = min((key for key in keys if key < end), key=lambda key: abs(key - start), default=None)
        if start is None:
            raise ValueError("Lavha videodan tashqarida")
        streams = [video, *container.streams.audio[:1]]
        with av.open(str(target), "w", format="mp4", options={"movflags": "faststart"}) as output:
            copies = {stream.index: output.add_stream_from_template(stream) for stream in streams}
            container.seek(int(start * av.time_base))
            finished: set[int] = set()
            last = start
            for packet in container.demux(streams):
                if packet.dts is None or packet.pts is None:
                    continue
                index = packet.stream.index
                if float(packet.dts * packet.time_base) >= end:
                    finished.add(index)
                    if len(finished) == len(streams):
                        break
                    continue
                if index in finished or float(packet.pts * packet.time_base) < start - 0.001:
                    continue
                if index == video.index:
                    last = max(last, float(packet.pts * packet.time_base))
                shift = round(start / packet.time_base)
                packet.pts -= shift
                packet.dts -= shift
                packet.stream = copies[index]
                output.mux(packet)
        width, height = video.codec_context.width, video.codec_context.height
    with av.open(str(target)) as clip:
        frame = next(clip.decode(clip.streams.video[0]), None)
        if frame is None:
            raise ValueError("Kesilgan lavha bo'sh")
        if frame.rotation % 180:  # telefon videosi yonboshlab yozilgan
            width, height = height, width
    return {"width": width, "height": height, "duration": max(1, round(last - start))}
