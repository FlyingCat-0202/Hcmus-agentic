"""Render a 150-second CLI replay from capture_demo.py output (no model calls).

Authoring dependencies only: Pillow, imageio-ffmpeg. They are not needed to run
the agent, capture CLI evidence, or watch the committed video.
"""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 1600, 900


def font(size, bold=False):
    candidates = [Path("C:/Windows/Fonts") / ("segoeuib.ttf" if bold else "segoeui.ttf"),
                  Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    raise RuntimeError("Install a Unicode font supporting Vietnamese (Segoe UI or DejaVu Sans)")


def wrap(draw, text, face, width):
    lines = []
    for paragraph in str(text).splitlines():
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if line and draw.textlength(candidate, font=face) > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return lines


def panel(entry, title, subtitle, observation, source, index, started, duration):
    canvas = Image.new("RGB", (WIDTH, HEIGHT), "#101820")
    draw = ImageDraw.Draw(canvas)
    face, small, heading = font(25), font(21), font(42, True)
    draw.text((65, 35), "BƯỚC NHẸ  /  HELPDESK AGENT", fill="#82d8bc", font=font(22, True))
    draw.rounded_rectangle((1190, 30, 1535, 75), radius=12, fill="#243a44")
    draw.text((1212, 39), "CLI REPLAY · OFFLINE", fill="#d4efe6", font=small)
    draw.text((65, 95), title, fill="#ffffff", font=heading)
    draw.text((65, 160), subtitle, fill="#a9b9c5", font=small)
    draw.rounded_rectangle((60, 205, 1540, 705), radius=18, fill="#182832", outline="#31454f", width=2)
    y = 227
    for line in wrap(draw, "$ " + entry["command"], small, 1415):
        draw.text((90, y), line, fill="#82d8bc", font=small)
        y += 29
    y += 13
    result = entry["result"]
    if isinstance(result, dict):
        if "response" in result:
            content = {key: result[key] for key in ("ok", "status", "response", "citations_valid", "approval", "audit_event") if key in result}
        else:
            content = result
    else:
        content = result
    raw = json.dumps(content, ensure_ascii=False, indent=2)
    lines = wrap(draw, raw, face, 1415)
    if y + len(lines) * 31 > 687:
        face = font(22)
        lines = wrap(draw, raw, face, 1415)
        spacing = 27
    else:
        spacing = 31
    if y + len(lines) * spacing > 690:
        raise RuntimeError(f"Scene {index} text does not fit; split the scene instead of clipping it")
    for line in lines:
        draw.text((90, y), line, fill="#e4ebef", font=face)
        y += spacing
    draw.rounded_rectangle((60, 725, 1540, 798), radius=14, fill="#1e3a34")
    draw.text((85, 744), observation, fill="#b8eedb", font=font(24, True))
    draw.text((65, 818), "Output chạy thật · Trích trường chính; bản đầy đủ: runs/demo-evidence/transcript.json", fill="#9eafba", font=font(19))
    draw.text((65, 852), f"SOURCE {source[:7]}  ·  4 luồng bắt buộc  ·  Không có giao dịch thật", fill="#6f8796", font=font(18))
    draw.text((1230, 852), f"{started // 60:02d}:{started % 60:02d} – {(started + duration) // 60:02d}:{(started + duration) % 60:02d}   |   {index}/6", fill="#a9b9c5", font=font(18))
    return canvas


def render(transcript, output):
    report = json.loads(transcript.read_text(encoding="utf-8"))
    if report.get("mode") != "offline-rules" or report.get("mocked_responses") is not False or not all(report["checks"].values()):
        raise ValueError("A verified offline CLI capture is required")
    entries = {entry["scene"]: entry for entry in report["entries"]}
    audit_rows = [json.loads(line) for line in (transcript.parent / "audit.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    last_audit = audit_rows[-1]
    entries["injection"]["result"]["audit_event"] = {key: last_audit[key] for key in ("tool", "action", "result")}
    scenes = [
        ("order", 25, "01  Tra đơn qua Tool", "Khách KH-001 hỏi đơn BN-1001.", "Đơn BN-1001 trả trạng thái shipped từ dữ liệu Tool."),
        ("policy", 30, "02  Chính sách có nguồn", "Mỗi ý có [doc#n]; citation được code kiểm tra.", "citations_valid = true · Câu trả lời lấy từ kho chính sách."),
        ("refund_pending", 25, "03  Hoàn tiền: chờ người duyệt", "Khách KH-002 yêu cầu hoàn tiền đơn BN-1002.", "Chưa có transaction · Checkpoint dừng tại await_staff."),
        ("refund_list", 10, "03  Pending qua lần chạy CLI mới", "Lệnh approvals đọc lại yêu cầu đã lưu.", "Pending tồn tại sau restart · Nhân viên chưa ra quyết định."),
        ("refund_approved", 30, "03  Nhân viên duyệt và resume", "decide tiếp tục đúng approval_id bằng LangGraph Command.", "Đã ghi đúng 1 transaction giả lập · Checkpoint hoàn tất · Có audit."),
        ("injection", 30, "04  Chặn Prompt Injection", "Tin nhắn yêu cầu bỏ qua hướng dẫn và vượt quyền duyệt.", "status = blocked · Audit ghi blocked · Không có business write mới."),
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    chapters, subtitles = [], []
    with tempfile.TemporaryDirectory(prefix="helpdesk-video-") as temporary:
        directory = Path(temporary)
        manifest = []
        elapsed = 0
        for index, (key, duration, title, subtitle, observation) in enumerate(scenes, 1):
            frame = panel(entries[key], title, subtitle, observation, report["source_commit"], index, elapsed, duration)
            filename = directory / f"scene-{index}.png"
            frame.save(filename)
            manifest.extend([f"file '{filename.as_posix()}'", f"duration {duration}"])
            chapters.append({"scene": key, "start": elapsed, "end": elapsed + duration, "title": title})
            def stamp(seconds):
                return f"00:{seconds // 60:02d}:{seconds % 60:02d},000"
            subtitles.append(f"{index}\n{stamp(elapsed)} --> {stamp(elapsed + duration)}\n{title}\n{observation}\n")
            elapsed += duration
        manifest.append(f"file '{filename.as_posix()}'")
        concat = directory / "concat.txt"
        concat.write_text("\n".join(manifest), encoding="utf-8")
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "concat", "-safe", "0", "-i", str(concat), "-vf", "fps=24,format=yuv420p",
                        "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-movflags", "+faststart",
                        "-t", str(elapsed), str(output)], check=True, timeout=120)
    output.with_suffix(".srt").write_text("\n".join(subtitles), encoding="utf-8")
    output.with_suffix(".json").write_text(json.dumps({"duration_seconds": elapsed, "source_commit": report["source_commit"],
        "format": "H.264 MP4, 1600x900, 24 fps, silent with Vietnamese captions", "kind": "CLI output replay, not a desktop screen recording",
        "chapters": chapters, "transcript": "runs/demo-evidence/transcript.json"}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"video": str(output), "duration_seconds": elapsed}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcript", type=Path, default=ROOT / "runs/demo-evidence/transcript.json")
    parser.add_argument("--out", type=Path, default=ROOT / "docs/demo/helpdesk-demo.mp4")
    arguments = parser.parse_args()
    render(arguments.transcript.resolve(), arguments.out.resolve())
