import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from xml.etree import ElementTree

import numpy as np
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, XRayAngiographicImageStorage, generate_uid

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dsa_cine_curves.py"
sys.path.insert(0, str(SCRIPT.parent))
from dsa_cine_curves import analyze, frame_axis

BOXES = {"feeder":[0,0,2,2],"nidus":[3,0,2,2],"vein":[6,0,2,2]}


def fake_frames():
    pixels = np.full((15, 8, 12), 100, dtype=np.uint16)
    for i, name in enumerate(BOXES):
        x, y, w, h = BOXES[name]
        start = 3 + i*2
        for k, signal in enumerate([5, 20, 40, 20, 5]):
            pixels[start+k, y:y+h, x:x+w] -= signal
    return pixels


class CineTest(unittest.TestCase):
    def test_variable_time_and_missing_tags(self):
        ds = SimpleNamespace(FrameTimeVector=[0, 20, 35, 40, 50])
        x, unit, src = frame_axis(ds, 5)
        np.testing.assert_allclose(x, [0,.02,.055,.095,.145])
        self.assertEqual((unit, src), ("s", "FrameTimeVector"))
        self.assertEqual(frame_axis(SimpleNamespace(CineRate=15), 5)[1], "frame")
        with self.assertRaisesRegex(ValueError, "FrameTimeVector"):
            frame_axis(SimpleNamespace(FrameTimeVector=[0,20,0,20,20]), 5)

    def test_dark_contrast_and_flat_roi(self):
        axis = np.arange(15) * .1
        data = fake_frames()
        curves, timing = analyze(data, axis, BOXES, 3, "dark")
        self.assertAlmostEqual(timing["rois"]["feeder"]["peak"], .5)
        self.assertAlmostEqual(timing["feeder_to_vein_arrival_delay"], .4)
        self.assertEqual(curves["feeder"].max(), 40)
        data[:, :2, 6:8] = 100
        _, timing = analyze(data, axis, BOXES, 3, "dark")
        self.assertIsNone(timing["rois"]["vein"]["arrival"])
        self.assertIsNone(timing["feeder_to_vein_arrival_delay"])

    def test_overlap_and_truncated_peak(self):
        axis = np.arange(15)
        data = fake_frames()
        with self.assertRaisesRegex(ValueError, "overlap"):
            analyze(data, axis, {**BOXES, "vein":[1,1,2,2]}, 3, "dark")
        data[-2:, :2, 6:8] = np.array([30, 20], dtype=np.uint16)[:,None,None]
        _, timing = analyze(data, axis, BOXES, 3, "dark")
        self.assertIn("peak_not_resolved_before_end", timing["rois"]["vein"]["flags"])
        self.assertIsNone(timing["rois"]["vein"]["peak"])

    def test_real_dicom_decode_and_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            meta = FileMetaDataset()
            meta.TransferSyntaxUID = ExplicitVRLittleEndian
            meta.MediaStorageSOPClassUID = XRayAngiographicImageStorage
            meta.MediaStorageSOPInstanceUID = generate_uid()
            ds = FileDataset(str(d/"cine.dcm"), {}, file_meta=meta, preamble=b"\x00"*128)
            ds.SOPClassUID = meta.MediaStorageSOPClassUID
            ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
            ds.Modality, ds.PhotometricInterpretation = "XA", "MONOCHROME2"
            ds.NumberOfFrames, ds.Rows, ds.Columns, ds.SamplesPerPixel = 15, 8, 12, 1
            ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 0
            ds.FrameTime = 100
            ds.PatientID = "SYNTHETIC_NOT_IN_REPORT"
            ds.PixelData = fake_frames().astype("<u2").tobytes()
            ds.save_as(d/"cine.dcm", enforce_file_format=True)
            (d/"rois.json").write_text(json.dumps(BOXES))
            out = d/"out"
            cmd = [sys.executable, str(SCRIPT), str(d/"cine.dcm"), str(d/"rois.json"), str(out),
                   "--baseline-frames", "3", "--polarity", "dark"]
            subprocess.run(cmd, check=True, capture_output=True)
            summary = (out/"summary.json").read_text()
            self.assertNotIn(ds.PatientID, summary)
            self.assertAlmostEqual(json.loads(summary)["feeder_to_vein_arrival_delay"], .4)
            with (out/"curves.csv").open() as stream:
                self.assertEqual(len(list(csv.reader(stream))), 16)
            ElementTree.parse(out/"curves.svg")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
