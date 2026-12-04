"""Automated unit tests for category-specific priority assessment."""

import unittest

from app.services.priority_service import assess_complaint_priority


class TestPriorityService(unittest.TestCase):
    def test_pothole_road_levels(self):
        self.assertEqual(
            assess_complaint_priority("Small surface crack near curb", "POTHOLE_ROAD").suggested_priority,
            "LOW",
        )
        self.assertEqual(
            assess_complaint_priority("Ordinary pothole on residential lane", "POTHOLE_ROAD").suggested_priority,
            "MEDIUM",
        )
        self.assertEqual(
            assess_complaint_priority("Large pothole on busy main road causing swerving", "POTHOLE_ROAD").suggested_priority,
            "HIGH",
        )
        self.assertEqual(
            assess_complaint_priority("Major road collapse and deep sinkhole", "POTHOLE_ROAD").suggested_priority,
            "CRITICAL",
        )

    def test_garbage_accumulation_not_overprioritized(self):
        small = assess_complaint_priority(
            "Small household garbage pile near gate, not blocking traffic",
            "GARBAGE_ACCUMULATION",
        )
        self.assertEqual(small.suggested_priority, "LOW")

        moderate = assess_complaint_priority(
            "Garbage bin has not been cleared for two days",
            "GARBAGE_ACCUMULATION",
        )
        self.assertEqual(moderate.suggested_priority, "MEDIUM")

        large = assess_complaint_priority(
            "Large accumulation of garbage blocking the main road",
            "GARBAGE_ACCUMULATION",
        )
        self.assertEqual(large.suggested_priority, "HIGH")

    def test_negation_not_blocking_traffic(self):
        res = assess_complaint_priority(
            "Debris on roadside, not blocking traffic at all",
            "ENCROACHMENT",
        )
        self.assertEqual(res.suggested_priority, "MEDIUM")

    def test_street_light_levels(self):
        self.assertEqual(
            assess_complaint_priority("Single streetlight flickering", "STREET_LIGHT").suggested_priority,
            "LOW",
        )
        self.assertEqual(
            assess_complaint_priority("Exposed live wire sparking from broken pole", "STREET_LIGHT").suggested_priority,
            "CRITICAL",
        )

    def test_drainage_and_water_supply(self):
        self.assertEqual(
            assess_complaint_priority("Minor localized drain silt", "DRAINAGE_SEWAGE").suggested_priority,
            "LOW",
        )
        self.assertEqual(
            assess_complaint_priority("Open uncovered manhole with sewage overflow", "DRAINAGE_SEWAGE").suggested_priority,
            "CRITICAL",
        )
        self.assertEqual(
            assess_complaint_priority("Small localized tap leakage", "WATER_SUPPLY").suggested_priority,
            "LOW",
        )
        self.assertEqual(
            assess_complaint_priority("Continuous leakage from broken pipe", "WATER_SUPPLY").suggested_priority,
            "HIGH",
        )

    def test_other_category_not_automatically_high(self):
        res = assess_complaint_priority("Broken bench in neighborhood park", "OTHER")
        self.assertEqual(res.suggested_priority, "MEDIUM")
        self.assertTrue(res.review_required)


if __name__ == "__main__":
    unittest.main()
