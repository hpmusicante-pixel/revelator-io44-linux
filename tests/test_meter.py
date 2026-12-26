import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDoubleSpinBox
from revelator_widgets import ReductionMeter, SmoothBallisticMeter


class MeterTest(unittest.TestCase):
    def test_peak_light_holds_then_clears_without_new_samples(self):
        app = QApplication.instance() or QApplication([])
        for stereo in (False, True):
            with self.subTest(stereo=stereo):
                meter = SmoothBallisticMeter(stereo)
                meter.resize(meter.width(), 165)
                self.assertEqual(meter.peak_light.interval(), 1500)
                meter.peak_light.setInterval(50)

                def light_color():
                    return meter.grab().toImage().pixelColor(2, 2).name()

                meter.push_levels(0.99, 0.99)
                self.assertEqual(light_color(), "#0d0f13")
                meter.push_levels(0 if stereo else 1, 1 if stereo else 0)
                meter.push_levels(0, 0)
                self.assertEqual(light_color(), "#ff3939")
                QTest.qWait(100)
                self.assertEqual(light_color(), "#0d0f13")

    def test_reduction_grows_down_from_top(self):
        app = QApplication.instance() or QApplication([])
        meter = ReductionMeter()
        meter.resize(7, 165)
        for value, height in ((0, 0), (9, 39), (18, 78), (36, 156), (96, 156), (None, 0)):
            meter.set_reduction(value)
            image = meter.grab().toImage()
            blue = [y for y in range(165) if image.pixelColor(3, y).name() == "#42baff"]
            self.assertEqual(blue, list(range(8, 8 + height)))

    def test_compressor_transfer(self):
        from revelator_widgets import compressor_output

        # 4:1 above -20 dB with 3 dB makeup.
        self.assertEqual(compressor_output(-40, .75, .01, -20, 3), -37)
        self.assertEqual(compressor_output(-8, .75, .01, -20, 3), -14)
        self.assertEqual(compressor_output(-20, .75, 4, -20, 3), -17.375)

    def test_compressor_graph_tracks_edits_models_and_bypass(self):
        from revelator_fatchannel import FatChannelPanel

        app = QApplication.instance() or QApplication([])
        panel = FatChannelPanel(lambda *args: None, lambda: None)
        graph = panel.graph
        panel.s_cp_th[0].setValue(-30)
        self.assertEqual(graph.params[2], -30)
        for model in ("FET", "Tube", "Studio"):
            panel.selectors["comp"].setCurrentText(model)
            self.assertIsNotNone(graph.params)
            active = graph.grab().toImage()
            panel.set_fx_enabled(False)
            self.assertNotEqual(graph.grab().toImage(), active)
            panel.set_fx_enabled(True)
        panel.btn_comp.setChecked(False)
        self.assertIsNone(graph.params)

    def test_gate_and_expander_transfer(self):
        from revelator_widgets import gate_output

        self.assertEqual(gate_output(-55, -40, False, -55), -55)
        self.assertEqual(gate_output(-56, -40, False, -55), -96)
        self.assertEqual(gate_output(-56, -40, True, -55), -57)
        self.assertEqual(gate_output(-100, -40, True, -55), -140)

    def test_gate_graph_edits_bypass_and_channel_change(self):
        from revelator_fatchannel import FatChannelPanel

        app = QApplication.instance() or QApplication([])
        panel = FatChannelPanel(lambda *args: None, lambda: None)
        graph = panel.gate_graph
        panel.btn_gate.setChecked(True)
        panel.s_gate_th[0].setValue(-42)
        panel.s_gate_rng[0].setValue(-24)
        self.assertEqual(graph.params, (-24, 1, -42))
        active = graph.grab().toImage()
        panel.set_fx_enabled(False)
        self.assertNotEqual(graph.grab().toImage(), active)
        panel.channel_tabs.setCurrentIndex(1)
        self.assertTrue(graph.fx_enabled)
        self.assertIsNone(graph.params)

    def test_combined_response_and_bypass(self):
        from revelator_fatchannel import FatChannelPanel

        app = QApplication.instance() or QApplication([])
        panel = FatChannelPanel(lambda *args: None, lambda: None)
        graph = panel.combined_graph
        panel.btn_gate.setChecked(True)
        panel.s_gate_th[0].setValue(-20)
        panel.s_cp_th[0].setValue(-30)
        panel.s_cp_rat[1].setValue(4)
        # Expansion takes -24 to -28, then 4:1 compression takes it to -29.5.
        self.assertAlmostEqual(graph.output(-24, *graph.params), -29.5)
        self.assertEqual(list(graph.thresholds(graph.params)), [-20, -25])
        active = graph.grab().toImage()
        panel.set_fx_enabled(False)
        self.assertNotEqual(graph.grab().toImage(), active)
        panel.set_fx_enabled(True)
        panel.btn_gate.setChecked(False)
        self.assertAlmostEqual(graph.output(-24, *graph.params), -28.5)
        panel.btn_lim.setChecked(True)
        threshold = panel.findChild(QDoubleSpinBox, "limit.threshold")
        threshold.setValue(-24)
        self.assertEqual(graph.output(0, *graph.params), -24)
        self.assertAlmostEqual(graph.output(-24, *graph.params), -28.5)
        panel.btn_comp.setChecked(False)
        threshold.setValue(-6.5)
        self.assertEqual(graph.output(-3, *graph.params), -6.5)
        threshold.setValue(0)
        self.assertEqual(graph.output(-3, *graph.params), -3)
        panel.btn_lim.setChecked(False)
        self.assertIsNone(graph.params)
