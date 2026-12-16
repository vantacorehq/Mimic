from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "media"
WIDTH, HEIGHT = 640, 360
BG = (7, 12, 20)
PANEL = (13, 22, 34)
BORDER = (35, 54, 72)
TEXT = (225, 236, 246)
MUTED = (115, 139, 160)
CYAN = (52, 211, 207)
BLUE = (76, 145, 255)
GREEN = (78, 210, 151)
AMBER = (246, 190, 92)
FRAMES = 12


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    candidates = (
        Path("/usr/share/fonts/truetype/dejavu") / name,
        Path("/usr/share/fonts/dejavu") / name,
    )
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default()


TITLE = load_font(21, True)
HEADING = load_font(14, True)
BODY = load_font(11)
SMALL = load_font(9)


def canvas(title: str, subtitle: str, frame: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((16, 14, 624, 66), 10, fill=PANEL, outline=BORDER, width=1)
    draw.rounded_rectangle((29, 30, 42, 43), 3, fill=CYAN)
    draw.text((52, 25), "MIMIC", font=HEADING, fill=TEXT)
    draw.text((52, 43), "CONTROLLED WORKFLOW ENGINE", font=SMALL, fill=MUTED)
    draw.text((464, 34), "LOCAL / SQLITE / AUDIT", font=SMALL, fill=MUTED)
    draw.text((24, 82), title, font=TITLE, fill=TEXT)
    draw.text((24, 111), subtitle, font=BODY, fill=MUTED)
    draw.rounded_rectangle((24, 332, 616, 337), 2, fill=(25, 39, 54))
    draw.rounded_rectangle((24, 332, 24 + int(592 * (frame + 1) / FRAMES), 337), 2, fill=CYAN)
    draw.text((24, 343), "MIMIC  •  LIVE EXECUTION TRACE", font=SMALL, fill=MUTED)
    draw.text((570, 343), f"{frame + 1:02d}/{FRAMES:02d}", font=SMALL, fill=MUTED)
    return image, draw


def make_console() -> list[Image.Image]:
    frames = []
    steps = (
        ("01", "Order intake", "Validate and normalize order lines"),
        ("02", "Inventory reserve", "Wait for explicit operator approval"),
        ("03", "Fulfillment", "Build manifest from reserved stock"),
    )
    for frame in range(FRAMES):
        image, draw = canvas(
            "Workflow execution",
            "Order VC-2048  /  deterministic agents  /  approval-gated execution",
            frame,
        )
        draw.rounded_rectangle((24, 138, 390, 320), 12, fill=PANEL, outline=BORDER)
        draw.text((42, 153), "EXECUTION PIPELINE", font=SMALL, fill=MUTED)
        active = min(frame // 4, 2)
        for index, (number, name, description) in enumerate(steps):
            y = 181 + index * 43
            complete = index < active or (index == 0 and frame >= 3) or (index == 1 and frame >= 8)
            current = index == active and not complete
            color = GREEN if complete else AMBER if current else BORDER
            draw.rounded_rectangle((42, y, 76, y + 29), 6, fill=(19, 38, 49), outline=color)
            draw.text((50, y + 8), number, font=SMALL, fill=color)
            draw.text((88, y), name, font=BODY, fill=TEXT if complete or current else MUTED)
            draw.text((88, y + 17), description, font=SMALL, fill=MUTED)
            if complete:
                draw.ellipse((354, y + 7, 368, y + 21), fill=GREEN)
                draw.line((357, y + 14, 361, y + 18, 366, y + 10), fill=BG, width=2)
            elif current:
                draw.arc(
                    (353, y + 6, 369, y + 22),
                    start=frame * 35,
                    end=frame * 35 + 250,
                    fill=AMBER,
                    width=3,
                )

        draw.rounded_rectangle((406, 138, 616, 225), 12, fill=PANEL, outline=BORDER)
        draw.text((424, 154), "RUN STATUS", font=SMALL, fill=MUTED)
        status = "COMPLETED" if frame >= 10 else "AWAITING APPROVAL" if frame >= 5 else "RUNNING"
        color = GREEN if frame >= 10 else AMBER if frame >= 5 else CYAN
        draw.text((424, 178), status, font=HEADING, fill=color)
        draw.text((424, 202), "run_7f3a  •  3 steps", font=SMALL, fill=MUTED)

        draw.rounded_rectangle((406, 239, 616, 320), 12, fill=PANEL, outline=BORDER)
        draw.text((424, 254), "INVENTORY SNAPSHOT", font=SMALL, fill=MUTED)
        draw.text((424, 276), "KEYBOARD", font=SMALL, fill=MUTED)
        draw.text((560, 274), "3 units", font=BODY, fill=TEXT)
        draw.text((424, 298), "MOUSE", font=SMALL, fill=MUTED)
        draw.text((560, 296), "5 units", font=BODY, fill=TEXT)
        frames.append(image)
    return frames


def make_audit() -> list[Image.Image]:
    events = (
        ("run.created", "workflow accepted", CYAN),
        ("step.started", "order_intake", BLUE),
        ("step.completed", "validated order", GREEN),
        ("step.awaiting_approval", "inventory reservation", AMBER),
        ("step.approved", "warehouse-operator", GREEN),
        ("step.started", "inventory_agent", BLUE),
        ("step.completed", "reservation committed", GREEN),
        ("step.started", "fulfillment_agent", BLUE),
        ("step.completed", "pick manifest created", GREEN),
        ("run.completed", "all steps committed", GREEN),
    )
    frames = []
    for frame in range(FRAMES):
        image, draw = canvas(
            "Append-only audit trail",
            "Ordered events  /  SHA-256 hash chain  /  verifiable JSONL export",
            frame,
        )
        draw.rounded_rectangle((24, 138, 430, 320), 12, fill=PANEL, outline=BORDER)
        draw.text((42, 153), "EVENT STREAM", font=SMALL, fill=MUTED)
        visible = min(len(events), max(2, frame + 1))
        start = max(0, visible - 6)
        for row, (event, detail, color) in enumerate(events[start:visible]):
            y = 180 + row * 22
            draw.ellipse((43, y + 2, 51, y + 10), fill=color)
            draw.text((62, y), event, font=SMALL, fill=TEXT)
            draw.text((272, y), detail, font=SMALL, fill=MUTED)
            if row < min(5, visible - start - 1):
                draw.line((47, y + 11, 47, y + 22), fill=BORDER, width=1)

        draw.rounded_rectangle((446, 138, 616, 320), 12, fill=PANEL, outline=BORDER)
        draw.text((464, 154), "CHAIN VERIFY", font=SMALL, fill=MUTED)
        verified = frame >= 10
        color = GREEN if verified else CYAN
        draw.ellipse((500, 180, 562, 242), outline=color, width=3)
        if verified:
            draw.line((515, 211, 527, 223, 548, 197), fill=GREEN, width=5)
            draw.text((476, 256), "CHAIN VALID", font=HEADING, fill=GREEN)
            draw.text((480, 280), "10 events verified", font=SMALL, fill=MUTED)
        else:
            draw.arc(
                (500, 180, 562, 242),
                start=frame * 36,
                end=frame * 36 + 245,
                fill=CYAN,
                width=4,
            )
            draw.text((474, 256), "VERIFYING", font=HEADING, fill=CYAN)
            draw.text((480, 280), f"{visible} / 10 events", font=SMALL, fill=MUTED)
        draw.text((464, 300), "SHA-256  •  JSONL", font=SMALL, fill=MUTED)
        frames.append(image)
    return frames


def save_animation(name: str, frames: list[Image.Image]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    palette_frames = [
        frame.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        for frame in frames
    ]
    palette_frames[0].save(
        OUTPUT / name,
        save_all=True,
        append_images=palette_frames[1:],
        duration=420,
        loop=0,
        optimize=True,
        disposal=2,
    )


def make_static_assets() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    logo = Image.new("RGB", (512, 512), BG)
    draw = ImageDraw.Draw(logo)
    draw.rounded_rectangle((28, 28, 484, 484), 92, fill=(11, 17, 27), outline=BORDER, width=7)
    draw.rounded_rectangle((52, 52, 460, 460), 72, outline=(35, 55, 75), width=3)
    mark_font = load_font(250, True)
    bounds = draw.textbbox((0, 0), "M", font=mark_font)
    draw.text(
        ((512 - (bounds[2] - bounds[0])) / 2 - bounds[0], 105 - bounds[1]),
        "M",
        font=mark_font,
        fill=CYAN,
        stroke_width=2,
        stroke_fill=BLUE,
    )
    draw.ellipse((385, 88, 425, 128), fill=GREEN)
    logo.save(OUTPUT / "mimic-mark.png", optimize=True)

    width, height = 1200, 360
    diagram = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(diagram)
    title_font = load_font(26, True)
    stage_font = load_font(19, True)
    desc_font = load_font(13)
    small_font = load_font(14)
    draw.rounded_rectangle(
        (12, 12, width - 12, height - 12),
        22,
        fill=(12, 21, 34),
        outline=BORDER,
        width=2,
    )
    draw.text((42, 35), "WORKFLOW LIFECYCLE", font=title_font, fill=TEXT)
    draw.text(
        (42, 72),
        "Controlled transitions · explicit approval · verifiable history",
        font=small_font,
        fill=MUTED,
    )
    stages = [
        ("1", "DESIGN", "Validate the graph", CYAN),
        ("2", "SIMULATE", "No handler side effects", BLUE),
        ("3", "APPROVE", "Human authorization", AMBER),
        ("4", "EXECUTE", "Registered agents only", GREEN),
        ("5", "AUDIT", "SHA-256 hash chain", CYAN),
    ]
    xs = [40, 274, 508, 742, 976]
    for index, ((number, name, description, color), x) in enumerate(zip(stages, xs, strict=True)):
        draw.rounded_rectangle(
            (x, 132, x + 184, 252),
            15,
            fill=(20, 37, 56),
            outline=color,
            width=3,
        )
        draw.ellipse((x + 16, 148, x + 48, 180), fill=(30, 55, 75))
        draw.text((x + 27, 154), number, font=desc_font, fill=color)
        draw.text((x + 18, 194), name, font=stage_font, fill=TEXT)
        draw.text((x + 18, 223), description, font=desc_font, fill=MUTED)
        if index < len(stages) - 1:
            end = xs[index + 1] - 10
            draw.line((x + 191, 192, end, 192), fill=(99, 130, 156), width=3)
            draw.polygon([(end, 192), (end - 10, 185), (end - 10, 199)], fill=(99, 130, 156))
    draw.line((1068, 270, 1068, 296, 132, 296, 132, 270), fill=BLUE, width=3)
    draw.text(
        (600, 318),
        "Every transition is persisted and traceable",
        anchor="mm",
        font=small_font,
        fill=MUTED,
    )
    diagram.save(OUTPUT / "workflow-loop.png", optimize=True)


if __name__ == "__main__":
    save_animation("console-preview.gif", make_console())
    save_animation("audit-trace.gif", make_audit())
    make_static_assets()
