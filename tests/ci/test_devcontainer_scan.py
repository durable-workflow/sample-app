import datetime as dt
import importlib.util
import json
import pathlib
import tempfile
import unittest

DIRECTORY = pathlib.Path(__file__).resolve().parents[2] / "scripts/ci"
SPEC = importlib.util.spec_from_file_location("devcontainer_scan", DIRECTORY / "scan-devcontainer-image.py")
SCAN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCAN)


# A component negative scoped to a parent package. It was a live waiver for
# pip's vendored msgpack until the image dropped pip; the scanner still
# supports the shape, so the tests keep it as a fixture.
PARENT_SCOPED_EXCEPTION = json.loads('{"ids": ["CVE-2026-114613", "GHSA-j586-36cw-2gc2", "GHSA-6v7p-g79w-8964"], "purl": "pkg:pypi/msgpack@1.1.2", "requires_packages": ["pkg:pypi/pip@26.2.2", "pkg:pypi/pip@26.2.2+sample.1"], "reason": "This exact pip wheel contains only msgpack\'s pure-Python fallback, not the affected C/Cython extension.", "evidence": "https://github.com/durable-workflow/sample-app/issues/280#issuecomment-6514801704", "sources": ["acquired package info from SBOM: /opt/sample-app-playground/python/lib/python3.11/site-packages/pip/_vendor/bom.cdx.json"]}')


class ScanPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((DIRECTORY / "devcontainer-security.json").read_text())
        self.policy["exceptions"].insert(0, PARENT_SCOPED_EXCEPTION)
        self.report = {"SchemaVersion": 2, "Metadata": {"OS": {"Family": "debian", "Name": "12"}},
                       "Results": [{"Type": kind, "Packages": [{"Name": "fixture"}], "Vulnerabilities": []}
                                   for kind in self.policy["required_package_types"]]}
        rule = self.policy["exceptions"][0]
        self.spdx = {"packages": [self.package(rule["purl"], rule["sources"][0]),
                                  self.package(rule["requires_packages"][0], "installed pip") ]}

    def package(self, purl, source):
        return {"name": "fixture", "sourceInfo": source,
                "externalRefs": [{"referenceType": "purl", "referenceLocator": purl}]}

    def finding(self, identifier="fixture-advisory", fixed="2.0", severity="HIGH", purl="pkg:pypi/example@1.0"):
        return {"VulnerabilityID": identifier, "PkgName": "fixture", "InstalledVersion": SCAN.purl_key(purl).rsplit("@", 1)[-1],
                "FixedVersion": fixed, "Severity": severity, "PkgIdentifier": {"PURL": purl}}

    def assess(self, finding):
        self.report["Results"][-1]["Vulnerabilities"] = [finding]
        return SCAN.assess_report(self.report, self.spdx, self.policy)

    def test_actionable_fixed_high_is_blocked(self):
        self.assertEqual(len(self.assess(self.finding())["blocked"]), 1)

    def test_supported_distribution_no_fix_inventory_is_reported(self):
        result = self.assess(self.finding(fixed=None, severity="HIGH"))
        self.assertEqual(result["blocked"], [])
        self.assertEqual(len(result["unfixed"]), 1)

    def test_unknown_unfixed_critical_is_blocked(self):
        self.assertEqual(len(self.assess(self.finding(fixed=None, severity="CRITICAL"))["blocked"]), 1)

    def test_fixed_finding_in_an_additional_cargo_graph_is_still_blocked(self):
        key = "pkg:cargo/vendor-fixture-dependency@1.0"
        self.spdx["packages"].append(self.package(key, "installed SDK integration fixture/Cargo.lock"))
        self.assertEqual(len(self.assess(self.finding(purl=key))["blocked"]), 1)

    def test_exact_reviewed_unfixed_critical_remains_visible_with_evidence(self):
        for rule in self.policy["reviewed_unfixed_critical"]:
            for source in rule["sources"]:
                with self.subTest(purl=rule["purl"], source=source):
                    self.spdx["packages"] = [self.package(rule["purl"], source)]
                    result = self.assess(self.finding(rule["ids"][0], fixed=None, severity="CRITICAL", purl=rule["purl"]))
                    self.assertEqual(result["blocked"], [])
                    self.assertEqual(result["reviewed_unfixed_critical"][0]["evidence"], rule["evidence"])

    def test_reviewed_critical_blocks_when_a_supported_fix_becomes_available(self):
        rule = self.policy["reviewed_unfixed_critical"][0]
        self.spdx["packages"] = [self.package(rule["purl"], rule["sources"][0])]
        self.assertEqual(len(self.assess(self.finding(rule["ids"][0], severity="CRITICAL", purl=rule["purl"]))["blocked"]), 1)

    def test_reviewed_critical_does_not_cover_a_different_source(self):
        rule = self.policy["reviewed_unfixed_critical"][0]
        self.spdx["packages"] = [self.package(rule["purl"], "different package source")]
        self.assertEqual(len(self.assess(self.finding(rule["ids"][0], fixed=None, severity="CRITICAL", purl=rule["purl"]))["blocked"]), 1)

    def test_reviewed_component_negative_is_scoped_to_exact_source_and_parent(self):
        rule = self.policy["exceptions"][0]
        result = self.assess(self.finding(identifier=rule["ids"][0], purl=rule["purl"]))
        self.assertEqual(result["blocked"], [])
        self.assertEqual(len(result["component_negatives"]), 1)

    def test_same_package_also_installed_outside_reviewed_component_is_blocked(self):
        rule = self.policy["exceptions"][0]
        self.spdx["packages"].append(self.package(rule["purl"], "installed native extension"))
        self.assertEqual(len(self.assess(self.finding(identifier=rule["ids"][0], purl=rule["purl"]))["blocked"]), 1)

    def test_new_parent_version_does_not_inherit_a_waiver(self):
        rule = self.policy["exceptions"][0]
        self.spdx["packages"] = self.spdx["packages"][:1]
        self.assertEqual(len(self.assess(self.finding(identifier=rule["ids"][0], purl=rule["purl"]))["blocked"]), 1)

    def upstream_blocked(self, severity="HIGH", today=None, source=None, parent=True):
        rule = self.policy["upstream_blocked_high"][0]
        packages = [self.package(rule["purl"], source or rule["sources"][0])]
        if parent:
            packages.append(self.package(rule["requires_packages"][0], "installed npm"))
        self.spdx = {"packages": packages}
        self.report["Results"][-1]["Vulnerabilities"] = [
            self.finding(identifier=rule["ids"][0], fixed="8.0.0", severity=severity, purl=rule["purl"])]
        return rule, SCAN.assess_report(self.report, self.spdx, self.policy,
                                        today=today or dt.date.fromisoformat(rule["expires"]))

    def test_upstream_blocked_high_is_reported_until_it_expires(self):
        rule, result = self.upstream_blocked()
        self.assertEqual(result["blocked"], [])
        self.assertEqual(result["upstream_blocked_high"][0]["expires"], rule["expires"])
        self.assertEqual(result["upstream_blocked_high"][0]["upstream"], rule["upstream"])
        expired = dt.date.fromisoformat(rule["expires"]) + dt.timedelta(days=1)
        _, result = self.upstream_blocked(today=expired)
        self.assertEqual(len(result["blocked"]), 1)
        self.assertEqual(result["upstream_blocked_high"], [])

    def test_upstream_blocked_never_covers_a_critical_finding(self):
        _, result = self.upstream_blocked(severity="CRITICAL")
        self.assertEqual(len(result["blocked"]), 1)

    def test_upstream_blocked_is_scoped_to_its_exact_source_and_parent(self):
        _, result = self.upstream_blocked(source="installed elsewhere")
        self.assertEqual(len(result["blocked"]), 1)
        _, result = self.upstream_blocked(parent=False)
        self.assertEqual(len(result["blocked"]), 1)

    def test_every_upstream_blocked_rule_is_bounded_and_explained(self):
        for rule in self.policy["upstream_blocked_high"]:
            expires = dt.date.fromisoformat(rule["expires"])
            self.assertLessEqual(expires - dt.date.fromisoformat(rule["reviewed"]), dt.timedelta(days=45))
            self.assertTrue(rule["upstream"] and rule["evidence"] and rule["reason"])
            self.assertRegex(rule["purl"], r"@[^@]+$")

    def test_every_component_negative_requires_exact_package_version_and_source(self):
        for rule in self.policy["exceptions"]:
            for source in rule["sources"]:
                for identifier in rule["ids"]:
                    with self.subTest(purl=rule["purl"], source=source, identifier=identifier):
                        self.spdx["packages"] = [self.package(rule["purl"], source)] + [
                            self.package(parent, "required component") for parent in rule["requires_packages"]
                            if parent != rule["purl"]]
                        finding = self.finding(identifier, purl=rule["purl"], fixed=None, severity="CRITICAL")
                        result = self.assess(finding)
                        self.assertEqual(len(result["component_negatives"]), 1)
                        self.assertEqual(result["component_negatives"][0]["evidence"], rule["evidence"])
                        self.spdx["packages"][0]["sourceInfo"] = "unreviewed source"
                        self.assertEqual(len(self.assess(finding)["blocked"]), 1)
                        self.spdx["packages"][0] = self.package(rule["purl"], source)
                        self.assertEqual(len(self.assess(dict(finding, InstalledVersion=finding["InstalledVersion"] + ".new"))["blocked"]), 1)
                        self.spdx["packages"][0] = self.package(rule["purl"] + ".new", source)
                        self.assertEqual(len(self.assess(self.finding(identifier, purl=rule["purl"] + ".new",
                            fixed=None, severity="CRITICAL"))["blocked"]), 1)

    def test_every_reviewed_critical_requires_exact_package_version_and_source(self):
        for rule in self.policy["reviewed_unfixed_critical"]:
            for source in rule["sources"]:
                with self.subTest(purl=rule["purl"], source=source):
                    self.spdx["packages"] = [self.package(rule["purl"], source)]
                    finding = self.finding(rule["ids"][0], purl=rule["purl"], fixed=None, severity="CRITICAL")
                    self.assertEqual(len(self.assess(finding)["reviewed_unfixed_critical"]), 1)
                    self.assertEqual(len(self.assess(dict(finding, FixedVersion="new-supported-fix"))["blocked"]), 1)
                    self.spdx["packages"][0]["sourceInfo"] = "unreviewed source"
                    self.assertEqual(len(self.assess(finding)["blocked"]), 1)
                    self.spdx["packages"][0] = self.package(rule["purl"], source)
                    self.assertEqual(len(self.assess(dict(finding, InstalledVersion=finding["InstalledVersion"] + ".new"))["blocked"]), 1)
                    self.spdx["packages"][0] = self.package(rule["purl"] + ".new", source)
                    self.assertEqual(len(self.assess(self.finding(rule["ids"][0], purl=rule["purl"] + ".new",
                        fixed=None, severity="CRITICAL"))["blocked"]), 1)

    def test_missing_inventory_cannot_be_reported_as_clean(self):
        self.report["Results"][0]["Packages"] = []
        with self.assertRaisesRegex(ValueError, "omitted"):
            self.assess(self.finding())

    def test_conflicting_distro_is_refused(self):
        self.report["Metadata"]["OS"]["Name"] = "13"
        with self.assertRaisesRegex(ValueError, "distribution disagrees"):
            self.assess(self.finding())

    def test_database_freshness_requires_version_and_next_update(self):
        now = dt.datetime(2026, 10, 30, 5, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "metadata.json"
            metadata = {"Version": 2, "UpdatedAt": "2026-10-30T01:00:00Z", "NextUpdate": "2026-10-31T01:00:00Z"}
            path.write_text(json.dumps(metadata))
            self.assertEqual(SCAN.database_metadata(path, now), metadata)
            metadata["NextUpdate"] = "2026-10-30T02:00:00Z"
            path.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError, "expired"):
                SCAN.database_metadata(path, now)


class KernelHeaderTests(unittest.TestCase):
    """A CVE of the kernel is set aside while linux-libc-dev provably has only headers."""

    KEY = "pkg:deb/debian/linux-libc-dev@6.1.195-1"

    def setUp(self):
        self.policy = json.loads((DIRECTORY / "devcontainer-security.json").read_text())
        self.finding = {"VulnerabilityID": "CVE-1", "PkgName": "linux-libc-dev", "InstalledVersion": "6.1.195-1",
                        "FixedVersion": "", "Severity": "CRITICAL", "PkgIdentifier": {"PURL": self.KEY + "?arch=amd64"}}
        names = [f"usr/include/linux/h{number}.h" for number in range(499)] + ["usr/share/doc/linux-libc-dev/copyright"]
        self.files = [{"SPDXID": f"file-{number}", "fileName": name, "fileTypes": ["TEXT"]}
                      for number, name in enumerate(names)]
        self.package = {"SPDXID": "package", "name": "linux-libc-dev", "externalRefs": [
            {"referenceType": "purl", "referenceLocator": self.KEY + "?arch=amd64&upstream=linux"}]}

    def assess(self, listed=None):
        spdx = {"packages": [self.package], "files": self.files, "relationships": [
            {"spdxElementId": "package", "relationshipType": "CONTAINS", "relatedSpdxElement": file["SPDXID"]}
            for file in listed or self.files]}
        report = {"SchemaVersion": 2, "Metadata": {"OS": {"Family": "debian", "Name": "12"}}, "Results": [
            {"Type": kind, "Packages": [{"Name": "fixture"}], "Vulnerabilities": [self.finding] if kind == "debian" else []}
            for kind in self.policy["required_package_types"]]}
        return SCAN.assess_report(report, spdx, self.policy)

    def assert_blocked(self, listed=None):
        result = self.assess(listed)
        self.assertEqual((len(result["blocked"]), result["kernel_code_absent"]), (1, []))

    def test_a_kernel_cve_is_set_aside_and_stays_in_the_receipt(self):
        result = self.assess()
        self.assertEqual(result["blocked"], [])
        self.assertEqual([(row["id"], row["header_files"]) for row in result["kernel_code_absent"]], [("CVE-1", 500)])

    def test_only_the_kernels_header_package_is_covered(self):
        reference = self.package["externalRefs"][0]
        reference["referenceLocator"] = self.KEY + "?arch=amd64&upstream=other"
        self.assert_blocked()
        other = self.KEY.replace("linux-libc-dev", "linux-image-amd64")
        reference["referenceLocator"] = other + "?upstream=linux"
        self.finding["PkgIdentifier"]["PURL"] = other
        self.assert_blocked()

    def test_a_cve_with_a_fixed_version_is_blocked(self):
        self.finding["FixedVersion"] = "6.1.196-1"
        self.assert_blocked()
        self.finding["Severity"] = "HIGH"
        self.assert_blocked()

    def test_a_short_or_incomplete_list_of_files_proves_nothing(self):
        self.assert_blocked(self.files[:499])
        self.assert_blocked(self.files + [{"SPDXID": "file that the SBOM doesn't describe"}])

    def test_any_other_file_or_type_is_blocked(self):
        for change in ({"fileName": "usr/lib/module.ko"}, {"fileName": "usr/include/tool"}, {"fileName": "usr/src/x.h"},
                       {"fileTypes": ["BINARY"]}, {"fileTypes": ["TEXT", "BINARY"]}, {"fileTypes": []}):
            with self.subTest(change=change):
                original = self.files[0]
                self.files[0] = dict(original, **change)
                self.assert_blocked()
                self.files[0] = original


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((DIRECTORY / "devcontainer-security.json").read_text())

    def test_platform_sbom_must_name_the_pinned_generator(self):
        SCAN.verify_generator({"creationInfo": {"creators": [self.policy["sbom_creator"]]}}, self.policy)
        for spdx in ({}, {"creationInfo": {"creators": ["Tool: syft-unreviewed"]}}):
            with self.subTest(spdx=spdx), self.assertRaisesRegex(ValueError, "pinned generator"):
                SCAN.verify_generator(spdx, self.policy)


class DebianSourceIdentityTests(unittest.TestCase):
    def setUp(self):
        aliases = [("libaom3", "aom", "3.6.0-1+deb12u3"),
                   ("libmbedcrypto7", "mbedtls", "2.28.3-1"),
                   ("linux-libc-dev", "linux", "6.1.190-1"),
                   ("zlib1g", "zlib", "1:1.2.13.dfsg-1")]
        self.spdx = {"packages": [{"name": name, "versionInfo": version,
            "sourceInfo": "acquired package info from DPKG DB: /var/lib/dpkg/status",
            "externalRefs": [{"referenceType": "purl", "referenceLocator":
                f"pkg:deb/debian/{name}@{version}?arch=amd64&upstream={upstream}"}]}
            for name, upstream, version in aliases]}

    def test_source_aliases_are_preserved_without_mutating_attested_evidence(self):
        original = json.dumps(self.spdx, sort_keys=True)
        converted, mappings = SCAN.scanner_spdx(self.spdx)
        self.assertEqual(json.dumps(self.spdx, sort_keys=True), original)
        for package in converted["packages"]:
            key = SCAN.purl_key(package["externalRefs"][0]["referenceLocator"])
            row = mappings[key]
            self.assertEqual(package["sourceInfo"], f'built package from: {row["source_name"]} {row["source_version"]}')
            self.assertNotEqual(row["name"], row["source_name"])

    def test_explicit_source_version_survives_binary_version_and_epoch_difference(self):
        package = self.spdx["packages"][0]
        package.update(name="cpp", versionInfo="4:12.2.0-3")
        package["externalRefs"][0]["referenceLocator"] = "pkg:deb/debian/cpp@4%3A12.2.0-3?upstream=gcc-defaults%401.203"
        converted, _ = SCAN.scanner_spdx(self.spdx)
        self.assertEqual(converted["packages"][0]["sourceInfo"], "built package from: gcc-defaults 1.203")

    def test_scanner_must_return_each_exact_source_alias_and_version(self):
        _, mappings = SCAN.scanner_spdx(self.spdx)
        packages = [
            {"Name": "libaom3", "Version": "3.6.0-1+deb12u3", "SrcName": "aom", "SrcVersion": "3.6.0", "SrcRelease": "1+deb12u3"},
            {"Name": "libmbedcrypto7", "Version": "2.28.3-1", "SrcName": "mbedtls", "SrcVersion": "2.28.3", "SrcRelease": "1"},
            {"Name": "linux-libc-dev", "Version": "6.1.190-1", "SrcName": "linux", "SrcVersion": "6.1.190", "SrcRelease": "1"},
            {"Name": "zlib1g", "Version": "1:1.2.13.dfsg-1", "SrcName": "zlib", "SrcEpoch": 1, "SrcVersion": "1.2.13.dfsg", "SrcRelease": "1"},
        ]
        report = {"Results": [{"Type": "debian", "Packages": packages}]}
        packages[0]["SrcEpoch"] = None
        SCAN.verify_source_mappings(report, mappings)
        for package in packages:
            with self.subTest(name=package["Name"]):
                source = package.pop("SrcName")
                with self.assertRaisesRegex(ValueError, "lost or changed"):
                    SCAN.verify_source_mappings(report, mappings)
                package["SrcName"] = source
        packages[-1]["SrcEpoch"] = None
        with self.assertRaisesRegex(ValueError, "lost or changed"):
            SCAN.verify_source_mappings(report, mappings)
        packages[-1]["SrcEpoch"] = 1
        packages.pop()
        with self.assertRaisesRegex(ValueError, "omitted"):
            SCAN.verify_source_mappings(report, mappings)

    def test_malformed_or_conflicting_attested_debian_identity_is_refused(self):
        package = self.spdx["packages"][0]
        reference = package["externalRefs"][0]
        original = reference["referenceLocator"]
        for bad in [original + "&upstream=other", original.replace("upstream=aom", "upstream="),
                    original.replace("upstream=aom", "upstream=aom%40"), original.replace("libaom3@", "other@")]:
            with self.subTest(purl=bad):
                reference["referenceLocator"] = bad
                with self.assertRaises(ValueError):
                    SCAN.scanner_spdx(self.spdx)
        package["externalRefs"] = []
        with self.assertRaisesRegex(ValueError, "missing"):
            SCAN.scanner_spdx(self.spdx)

    def test_duplicate_attested_debian_package_is_refused(self):
        self.spdx["packages"].append(dict(self.spdx["packages"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            SCAN.scanner_spdx(self.spdx)


if __name__ == "__main__":
    unittest.main()
