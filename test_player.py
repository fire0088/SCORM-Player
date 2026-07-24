"""Unit tests: manifest parsing, CMI 1.2 conformance, package safety, storage."""
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scormplayer import cmi, manifest, package  # noqa: E402


MANIFEST_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="M1" version="1.2"
  xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
  <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
  <organizations default="ORG">
    <organization identifier="ORG">
      <title>Test Course</title>
      <item identifier="I1" identifierref="R1"><title>Module One</title>
        <adlcp:masteryscore>80</adlcp:masteryscore>
        <adlcp:datafromlms>hello</adlcp:datafromlms>
      </item>
      <item identifier="G1"><title>A Cluster</title>
        <item identifier="I2" identifierref="R2"><title>Nested Two</title></item>
      </item>
      <item identifier="I3" identifierref="MISSING"><title>Broken Ref</title></item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="R1" type="webcontent" adlcp:scormtype="sco" href="a/one.html">
      <file href="a/one.html"/>
      <dependency identifierref="RC"/>
    </resource>
    <resource identifier="R2" type="webcontent" adlcp:scormtype="sco"
              xml:base="sub/" href="two.html">
      <file href="two.html"/>
    </resource>
    <resource identifier="RC" type="webcontent" adlcp:scormtype="asset">
      <file href="shared/x.js"/>
    </resource>
  </resources>
</manifest>
"""


class TestManifest(unittest.TestCase):
    def setUp(self):
        self.m = manifest.parse(MANIFEST_XML)

    def test_metadata(self):
        self.assertEqual(self.m.identifier, "M1")
        self.assertEqual(self.m.scorm_version, "1.2")
        self.assertEqual(self.m.organization.title, "Test Course")

    def test_tree_shape_and_depth(self):
        flat = self.m.flatten()
        self.assertEqual([i.identifier for i in flat], ["I1", "G1", "I2", "I3"])
        self.assertEqual([i.depth for i in flat], [0, 0, 1, 0])

    def test_launch_resolution(self):
        by_id = {i.identifier: i for i in self.m.flatten()}
        self.assertEqual(by_id["I1"].href, "a/one.html")
        self.assertTrue(by_id["I1"].is_sco)
        # cluster item has no resource
        self.assertFalse(by_id["G1"].launchable)
        # dangling identifierref must not crash or invent a target
        self.assertEqual(by_id["I3"].href, "")

    def test_xml_base_is_applied(self):
        by_id = {i.identifier: i for i in self.m.flatten()}
        self.assertEqual(by_id["I2"].href, "sub/two.html")

    def test_item_metadata(self):
        by_id = {i.identifier: i for i in self.m.flatten()}
        self.assertEqual(by_id["I1"].mastery_score, 80.0)
        self.assertEqual(by_id["I1"].datafromlms, "hello")

    def test_rejects_non_manifest_root(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.parse(b"<nope/>")

    def test_rejects_malformed_xml(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.parse(b"<manifest><unclosed>")

    def test_requires_organizations(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.parse(b'<manifest identifier="x"/>')


class TestCMIPermissions(unittest.TestCase):
    def setUp(self):
        self.m = cmi.CMIModel()
        self.m.initialize()

    def test_read_only_element_rejects_write(self):
        self.assertEqual(self.m.set("cmi.core.student_id", "x"), "false")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_IS_READ_ONLY)

    def test_write_only_element_rejects_read(self):
        self.assertEqual(self.m.get("cmi.core.exit"), "")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_IS_WRITE_ONLY)

    def test_write_only_accepts_write(self):
        self.assertEqual(self.m.set("cmi.core.exit", "suspend"), "true")
        self.assertEqual(self.m.last_error, cmi.NO_ERROR)

    def test_children_keyword_is_not_writable(self):
        self.assertEqual(self.m.set("cmi.core._children", "x"), "false")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_IS_KEYWORD)

    def test_count_keyword_is_not_writable(self):
        self.assertEqual(self.m.set("cmi.interactions._count", "3"), "false")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_IS_KEYWORD)

    def test_unknown_element_is_not_implemented(self):
        self.assertEqual(self.m.get("cmi.nonsense.thing"), "")
        self.assertEqual(self.m.last_error, cmi.NOT_IMPLEMENTED)

    def test_branch_addressed_as_leaf(self):
        self.m.get("cmi.core")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_CANNOT_HAVE_CHILDREN)

    def test_calls_before_initialize_fail(self):
        m = cmi.CMIModel()
        self.assertEqual(m.get("cmi.core.lesson_status"), "")
        self.assertEqual(m.last_error, cmi.NOT_INITIALIZED)
        self.assertEqual(m.set("cmi.core.lesson_status", "completed"), "false")
        self.assertEqual(m.last_error, cmi.NOT_INITIALIZED)

    def test_calls_after_finish_fail(self):
        self.m.finish()
        self.assertEqual(self.m.get("cmi.core.lesson_status"), "")
        self.assertEqual(self.m.last_error, cmi.NOT_INITIALIZED)


class TestCMIDataTypes(unittest.TestCase):
    def setUp(self):
        self.m = cmi.CMIModel()
        self.m.initialize()

    def test_vocabulary_enforced(self):
        self.assertEqual(self.m.set("cmi.core.lesson_status", "completed"), "true")
        self.assertEqual(self.m.set("cmi.core.lesson_status", "finished"), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)

    def test_exit_vocabulary(self):
        for v in ("time-out", "suspend", "logout", ""):
            self.assertEqual(self.m.set("cmi.core.exit", v), "true", v)
        self.assertEqual(self.m.set("cmi.core.exit", "quit"), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)

    def test_timespan_format(self):
        self.assertEqual(self.m.set("cmi.core.session_time", "0000:03:20.50"), "true")
        self.assertEqual(self.m.set("cmi.core.session_time", "3 minutes"), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)
        self.assertEqual(self.m.set("cmi.core.session_time", "00:03:20"), "true")

    def test_decimal_and_blank(self):
        self.assertEqual(self.m.set("cmi.core.score.raw", "88"), "true")
        self.assertEqual(self.m.set("cmi.core.score.raw", "88.5"), "true")
        self.assertEqual(self.m.set("cmi.core.score.raw", ""), "true")
        self.assertEqual(self.m.set("cmi.core.score.raw", "high"), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)

    def test_string_length_limits(self):
        self.assertEqual(self.m.set("cmi.core.lesson_location", "x" * 255), "true")
        self.assertEqual(self.m.set("cmi.core.lesson_location", "x" * 256), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)
        self.assertEqual(self.m.set("cmi.suspend_data", "y" * 4096), "true")
        self.assertEqual(self.m.set("cmi.suspend_data", "y" * 4097), "false")

    def test_interaction_type_vocabulary(self):
        self.assertEqual(self.m.set("cmi.interactions.0.type", "choice"), "true")
        self.assertEqual(self.m.set("cmi.interactions.0.type", "essay"), "false")
        self.assertEqual(self.m.last_error, cmi.INCORRECT_DATA_TYPE)

    def test_interaction_result_accepts_vocab_or_decimal(self):
        self.assertEqual(self.m.set("cmi.interactions.0.result", "correct"), "true")
        self.assertEqual(self.m.set("cmi.interactions.0.result", "12.5"), "true")
        self.assertEqual(self.m.set("cmi.interactions.0.result", "maybe"), "false")


class TestCMICollections(unittest.TestCase):
    def setUp(self):
        self.m = cmi.CMIModel()
        self.m.initialize()

    def test_interaction_count_tracks_writes(self):
        self.assertEqual(self.m.get("cmi.interactions._count"), "0")
        self.m.set("cmi.interactions.0.id", "q1")
        self.assertEqual(self.m.get("cmi.interactions._count"), "1")
        self.m.set("cmi.interactions.4.id", "q5")
        self.assertEqual(self.m.get("cmi.interactions._count"), "5")

    def test_interactions_are_write_only(self):
        self.m.set("cmi.interactions.0.id", "q1")
        self.assertEqual(self.m.get("cmi.interactions.0.id"), "")
        self.assertEqual(self.m.last_error, cmi.ELEMENT_IS_WRITE_ONLY)

    def test_objectives_are_read_write(self):
        self.m.set("cmi.objectives.0.id", "obj1")
        self.m.set("cmi.objectives.0.status", "passed")
        self.assertEqual(self.m.get("cmi.objectives.0.id"), "obj1")
        self.assertEqual(self.m.get("cmi.objectives.0.status"), "passed")
        self.assertEqual(self.m.get("cmi.objectives._count"), "1")

    def test_children_lists(self):
        self.assertIn("lesson_status", self.m.get("cmi.core._children"))
        self.assertEqual(self.m.get("cmi.core.score._children"), "raw,min,max")
        self.assertIn("student_response", self.m.get("cmi.interactions._children"))

    def test_sub_collection_count(self):
        self.m.set("cmi.interactions.0.correct_responses.0.pattern", "A")
        self.m.set("cmi.interactions.0.correct_responses.1.pattern", "B")
        self.assertEqual(
            self.m.get("cmi.interactions.0.correct_responses._count"), "2")

    def test_extract_interactions(self):
        self.m.set("cmi.interactions.0.id", "q1")
        self.m.set("cmi.interactions.0.result", "correct")
        rows = self.m.interactions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "q1")
        self.assertEqual(rows[0]["result"], "correct")


class TestCMITime(unittest.TestCase):
    def test_parse_and_format_roundtrip(self):
        self.assertAlmostEqual(cmi.parse_timespan("0001:30:15.50"), 5415.5, places=2)
        self.assertEqual(cmi.format_timespan(5415.5), "0001:30:15.50")

    def test_total_time_accumulates_on_finish(self):
        m = cmi.CMIModel()
        m.initialize()
        m.set("cmi.core.session_time", "0000:10:00.00")
        m.finish()
        self.assertEqual(m.data["cmi.core.total_time"], "0000:10:00.00")

        m2 = cmi.CMIModel(m.snapshot())
        m2.initialize()
        m2.set("cmi.core.session_time", "0000:05:30.00")
        m2.finish()
        self.assertEqual(m2.data["cmi.core.total_time"], "0000:15:30.00")

    def test_finish_without_session_time_keeps_total(self):
        m = cmi.CMIModel({"cmi.core.total_time": "0000:07:00.00"})
        m.initialize()
        m.finish()
        self.assertEqual(m.data["cmi.core.total_time"], "0000:07:00.00")

    def test_invalid_timespan_is_zero(self):
        self.assertEqual(cmi.parse_timespan("garbage"), 0.0)


class TestPackageSafety(unittest.TestCase):
    def _zip(self, entries):
        fd, path = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        with zipfile.ZipFile(path, "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)
        return path

    def test_rejects_zip_slip(self):
        p = self._zip({"../evil.txt": "pwned", "imsmanifest.xml": MANIFEST_XML})
        with self.assertRaises(package.PackageError):
            package.load(p)
        os.unlink(p)

    def test_rejects_absolute_path(self):
        p = self._zip({"/etc/evil": "x", "imsmanifest.xml": MANIFEST_XML})
        with self.assertRaises(package.PackageError):
            package.load(p)
        os.unlink(p)

    def test_missing_manifest(self):
        p = self._zip({"a.html": "<html></html>"})
        with self.assertRaises(package.PackageError):
            package.load(p)
        os.unlink(p)

    def test_loads_valid_zip(self):
        p = self._zip({"imsmanifest.xml": MANIFEST_XML,
                       "a/one.html": "<html>one</html>"})
        pkg = package.load(p)
        self.assertEqual(pkg.title, "Test Course")
        self.assertIsNotNone(pkg.content_path("a/one.html"))
        pkg.cleanup()
        os.unlink(p)

    def test_content_path_refuses_traversal(self):
        p = self._zip({"imsmanifest.xml": MANIFEST_XML,
                       "a/one.html": "<html>one</html>"})
        pkg = package.load(p)
        self.assertIsNone(pkg.content_path("../../etc/passwd"))
        self.assertIsNone(pkg.content_path("a/../../../etc/passwd"))
        pkg.cleanup()
        os.unlink(p)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.s = package.Store(":memory:")
        self.s.ensure_learner("L1", "Tester")

    def test_attempt_is_stable(self):
        a = self.s.attempt_id("C", "L1", "I1")
        b = self.s.attempt_id("C", "L1", "I1")
        self.assertEqual(a, b)
        c = self.s.attempt_id("C", "L1", "I2")
        self.assertNotEqual(a, c)

    def test_cmi_roundtrip(self):
        a = self.s.attempt_id("C", "L1", "I1")
        self.s.save_cmi(a, {"cmi.core.lesson_status": "completed",
                            "cmi.core.score.raw": "91"})
        got = self.s.load_cmi(a)
        self.assertEqual(got["cmi.core.lesson_status"], "completed")
        self.assertEqual(got["cmi.core.score.raw"], "91")

    def test_save_is_upsert(self):
        a = self.s.attempt_id("C", "L1", "I1")
        self.s.save_cmi(a, {"cmi.core.score.raw": "50"})
        self.s.save_cmi(a, {"cmi.core.score.raw": "80"})
        self.assertEqual(self.s.load_cmi(a)["cmi.core.score.raw"], "80")

    def test_reset_clears_only_that_learner(self):
        a = self.s.attempt_id("C", "L1", "I1")
        self.s.save_cmi(a, {"cmi.core.lesson_status": "completed"})
        self.s.ensure_learner("L2", "Other")
        b = self.s.attempt_id("C", "L2", "I1")
        self.s.save_cmi(b, {"cmi.core.lesson_status": "completed"})
        self.s.reset("C", "L1")
        self.assertEqual(self.s.load_cmi(a), {})
        self.assertEqual(self.s.load_cmi(b)["cmi.core.lesson_status"], "completed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
