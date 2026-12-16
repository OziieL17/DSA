"""Research-only time–intensity analysis of a single native XA/RF DICOM cine."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

NAMES = ("feeder", "nidus", "vein")
COLORS = ("#155eef", "#9633a7", "#087d61")


def frame_axis(ds, count, frame_ms=None):
    """Honor variable frame intervals. Do not silently invent seconds."""
    if frame_ms is not None:
        step, source = float(frame_ms), "operator_frame_ms"
    elif hasattr(ds, "FrameTimeVector"):
        dt = np.asarray(ds.FrameTimeVector, dtype=float)
        if dt.shape != (count,) or not np.isfinite(dt).all() or dt[0] != 0 or np.any(dt[1:] <= 0):
            raise ValueError("Invalid FrameTimeVector; verify acquisition timing.")
        return np.cumsum(dt) / 1000, "s", "FrameTimeVector"
    elif hasattr(ds, "FrameTime"):
        step, source = float(ds.FrameTime), "FrameTime"
    else:
        return np.arange(count, dtype=float), "frame", "frame_index_only"
    if not np.isfinite(step) or step <= 0:
        raise ValueError("Frame interval must be positive and finite.")
    return np.arange(count, dtype=float) * step / 1000, "s", source


def boxes_checked(boxes, width, height):
    if not isinstance(boxes, dict) or set(boxes) != set(NAMES):
        raise ValueError("ROI JSON must contain exactly feeder, nidus and vein.")
    for key in NAMES:
        box = boxes[key]
        if not isinstance(box, list) or len(box) != 4 or any(type(i) is not int for i in box):
            raise ValueError(f"{key}: expected integer [x, y, width, height].")
        x, y, w, h = box
        if min(x, y) < 0 or min(w, h) < 1 or x + w > width or y + h > height:
            raise ValueError(f"{key}: ROI lies outside the image.")
    for i, first in enumerate(NAMES):
        x, y, w, h = boxes[first]
        for second in NAMES[i+1:]:
            a, b, c, d = boxes[second]
            if x < a+c and a < x+w and y < b+d and b < y+h:
                raise ValueError(f"ROI overlap: {first} / {second}.")
    return boxes


def analyze(frames, axis, boxes, baseline_frames, polarity, fraction=0.15):
    """ROI median at each frame; threshold arrival is an operational proxy."""
    data, axis = np.asarray(frames), np.asarray(axis, dtype=float)
    if data.ndim != 3 or len(data) < 5 or not np.issubdtype(data.dtype, np.number):
        raise ValueError("Expected a grayscale cine shaped (frames, rows, columns).")
    if axis.shape != (len(data),) or not np.isfinite(axis).all() or np.any(np.diff(axis) <= 0):
        raise ValueError("Expected one strictly increasing time or frame value per image.")
    if not 3 <= baseline_frames <= len(data)-2:
        raise ValueError("Select at least 3 precontrast frames and leave at least 2 later frames.")
    if polarity not in ("dark", "bright") or not 0 < fraction < 1:
        raise ValueError("Provide the correct stored-pixel polarity and an arrival fraction in (0,1).")
    boxes_checked(boxes, data.shape[2], data.shape[1])
    sign = -1 if polarity == "dark" else 1
    curves, measures = {}, {}
    for name in NAMES:
        x, y, w, h = boxes[name]
        signal = np.median(data[:, y:y+h, x:x+w], axis=(1, 2)).astype(float)
        if not np.isfinite(signal).all():
            raise ValueError(f"{name}: non-finite signal in ROI.")
        base = np.median(signal[:baseline_frames])
        response = sign * (signal - base)
        sigma = 1.4826 * np.median(np.abs(response[:baseline_frames]))
        peak = int(baseline_frames + np.argmax(response[baseline_frames:]))
        amplitude = float(response[peak])
        cutoff = max(fraction * amplitude, 3 * sigma, np.finfo(float).eps)
        indices = np.flatnonzero((response[:-1] >= cutoff) & (response[1:] >= cutoff))
        indices = indices[indices >= baseline_frames]
        arrival = int(indices[0]) if amplitude > cutoff and len(indices) else None
        peak_confirmed = arrival is not None and peak < len(data)-1 and bool(np.any(response[peak+1:] < amplitude))
        flags = []
        if arrival is None:
            flags.append("arrival_not_detected")
        elif arrival == baseline_frames:
            flags.append("arrival_at_first_postbaseline_frame")
        if arrival is not None and not peak_confirmed:
            flags.append("peak_not_resolved_before_end")
        curves[name] = response
        measures[name] = dict(arrival=float(axis[arrival]) if arrival is not None else None,
                              peak=float(axis[peak]) if peak_confirmed else None,
                              arrival_threshold=float(cutoff), flags=flags)
    first, last = (measures[key]["arrival"] for key in ("feeder", "vein"))
    delay = float(last-first) if first is not None and last is not None and last >= first else None
    return curves, {"rois": measures, "feeder_to_vein_arrival_delay": delay,
                    "delay_flag": "vein_before_feeder_review" if first is not None and last is not None and last < first else None}


def make_svg(axis, curves, unit):
    lo, hi = min(0., *(float(c.min()) for c in curves.values())), max(1., *(float(c.max()) for c in curves.values()))
    x0, y0, w, h = 74, 55, 650, 250
    def px(x): return x0+w*(x-axis[0])/(axis[-1]-axis[0])
    def py(y): return y0+h*(hi-y)/(hi-lo)
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="780" height="380" viewBox="0 0 780 380">',
             '<rect width="780" height="380" fill="white"/>',
             '<text x="74" y="26" font-family="sans-serif" font-size="18">DSA cine: contrast signal (research)</text>',
             f'<path d="M{x0},{y0}V{y0+h}H{x0+w}" stroke="#333" fill="none"/>',
             f'<path d="M{x0},{py(0):.2f}H{x0+w}" stroke="#aaa" fill="none"/>',
             '<g font-family="sans-serif" font-size="12">']
    labels = ("Aferente", "Nido", "Vena")
    for i, (name, color) in enumerate(zip(NAMES, COLORS)):
        points = " ".join(f"{px(x):.2f},{py(y):.2f}" for x, y in zip(axis, curves[name]))
        lines += [f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>',
                  f'<text x="{110+i*150}" y="364" fill="{color}">{labels[i]}</text>']
    for x in np.linspace(axis[0], axis[-1], 5):
        lines.append(f'<text x="{px(x):.2f}" y="324" text-anchor="middle">{x:.2f}</text>')
    for y in np.linspace(lo, hi, 5):
        lines.append(f'<text x="67" y="{py(y)+4:.2f}" text-anchor="end">{y:.1f}</text>')
    lines += [f'<text x="400" y="343" text-anchor="middle">{"Time (s)" if unit == "s" else "Frame index"}</text>',
              '<text transform="translate(17 190) rotate(-90)" text-anchor="middle">Baseline-corrected pixel signal</text>',
              '</g></svg>']
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dicom", type=Path, help="One de-identified grayscale XA/RF multiframe file")
    parser.add_argument("rois", type=Path, help="JSON with feeder, nidus and vein pixel rectangles")
    parser.add_argument("output", type=Path, help="New output directory (must not exist)")
    parser.add_argument("--baseline-frames", type=int, required=True)
    parser.add_argument("--polarity", choices=("dark", "bright"), required=True,
                        help="Contrast decreases (dark) or increases (bright) stored pixel values")
    parser.add_argument("--frame-ms", type=float, help="Known uniform interval; explicitly overrides metadata")
    parser.add_argument("--arrival-fraction", type=float, default=.15)
    args = parser.parse_args(argv)
    try:
        import pydicom
        ds = pydicom.dcmread(args.dicom)
        count = int(getattr(ds, "NumberOfFrames", 0))
        image_type = {str(value).upper() for value in getattr(ds, "ImageType", [])}
        if ("3DANGIO" in image_type or "1.2.840.10008.5.1.4.1.1.13.1.1" == str(getattr(ds, "SOPClassUID", "")) or
                getattr(ds, "Modality", None) not in ("XA", "RF") or count < 5 or
                int(getattr(ds, "SamplesPerPixel", 0)) != 1 or
                getattr(ds, "PhotometricInterpretation", "") not in ("MONOCHROME1", "MONOCHROME2")):
            raise ValueError("Expected a grayscale XA/RF multiframe DICOM cine, not a video export or 3D series.")
        axis, unit, source = frame_axis(ds, count, args.frame_ms)
        data = ds.pixel_array
        if data.ndim != 3 or data.shape[0] != count:
            raise ValueError("Decoded data do not match the DICOM frame count.")
        boxes = json.loads(args.rois.read_text(encoding="utf-8"))
        curves, summary = analyze(data, axis, boxes, args.baseline_frames, args.polarity, args.arrival_fraction)
        summary.update(axis_unit=unit, timing_source=source, baseline_frames=args.baseline_frames,
                       stored_pixel_polarity=args.polarity, arrival_fraction=args.arrival_fraction, roi_boxes=boxes,
                       research_only=True, measures_contrast_not_blood_flow=True)
        args.output.mkdir(exist_ok=False)
        with (args.output / "curves.csv").open("w", encoding="utf-8", newline="") as dst:
            writer = csv.writer(dst)
            writer.writerow(("frame_index", "time_s" if unit == "s" else "index_axis", *NAMES))
            writer.writerows((i, float(t), *(float(curves[n][i]) for n in NAMES)) for i, t in enumerate(axis))
        (args.output / "summary.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
        (args.output / "curves.svg").write_text(make_svg(axis, curves, unit), encoding="utf-8")
    except (ImportError, OSError, ValueError, RuntimeError, TypeError) as err:
        parser.exit(2, f"DSA cine: {err}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
