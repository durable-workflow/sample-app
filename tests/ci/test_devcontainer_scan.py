import copy
import datetime as dt
import hashlib
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

DIRECTORY = pathlib.Path(__file__).resolve().parents[2] / "scripts/ci"
RUST_SDK = "pkg:cargo/durable-workflow@" + json.loads(
    (DIRECTORY.parents[1] / "polyglot/qualified-artifact-tuple.json").read_text())["artifacts"]["sdk-rust"]
SPEC = importlib.util.spec_from_file_location("devcontainer_scan", DIRECTORY / "scan-devcontainer-image.py")
SCAN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCAN)


class ScanPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((DIRECTORY / "devcontainer-security.json").read_text())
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


class CargoInventoryTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((DIRECTORY / "devcontainer-security.json").read_text())
        self.expected = {RUST_SDK, "pkg:cargo/rustls@0.23.45"}
        self.digest = "a" * 64
        self.spdx = {"creationInfo": {"creators": [self.policy["sbom_creator"]]}, "packages": [
            {"name": key.split("/")[-1].split("@")[0], "versionInfo": key.rsplit("@", 1)[-1],
             "sourceInfo": self.policy["cargo_source"],
             "externalRefs": [{"referenceType": "purl", "referenceLocator": key}]} for key in sorted(self.expected)]}
        self.spdx["files"] = [{"fileName": self.policy["cargo_lock_path"],
                               "checksums": [{"algorithm": "SHA256", "checksumValue": self.digest}]}]

    def verify(self):
        return SCAN.verify_cargo_inventory(self.spdx, self.expected, self.digest, self.policy)

    def test_exact_authoritative_graph_is_required(self):
        self.assertEqual(self.verify(), 2)
        self.spdx["packages"].pop()
        with self.assertRaisesRegex(ValueError, "omitted or changed"):
            self.verify()

    def test_cached_dependency_graph_cannot_be_substituted(self):
        self.spdx["packages"][0]["sourceInfo"] = "acquired package info from rust cargo manifest: /home/laravel/.cargo/registry/src/unreviewed/Cargo.lock"
        with self.assertRaisesRegex(ValueError, "authoritative"):
            self.verify()

    def test_other_cargo_graphs_remain_visible_without_replacing_the_authoritative_graph(self):
        extra = copy.deepcopy(self.spdx["packages"][0])
        extra["sourceInfo"] = "acquired package info from rust cargo manifest: /vendor/sdk/tests/Cargo.lock"
        self.spdx["packages"].append(extra)
        self.assertEqual(self.verify(), 2)
        self.assertEqual(len(self.spdx["packages"]), 3)

    def test_duplicate_or_inconsistent_package_version_is_refused(self):
        self.spdx["packages"][0]["versionInfo"] += ".new"
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.verify()
        self.spdx["packages"][0]["versionInfo"] = self.spdx["packages"][0]["externalRefs"][0]["referenceLocator"].rsplit("@", 1)[-1]
        name = self.spdx["packages"][0]["name"]
        self.spdx["packages"][0]["name"] = "unreviewed"
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.verify()
        self.spdx["packages"][0]["name"] = name
        self.spdx["packages"].append(dict(self.spdx["packages"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.verify()

    def test_unpinned_generator_version_is_refused(self):
        self.spdx["creationInfo"]["creators"] = ["Tool: syft-unreviewed"]
        with self.assertRaisesRegex(ValueError, "pinned generator"):
            self.verify()

    def test_retained_lock_file_digest_must_be_unambiguous_and_exact(self):
        file = self.spdx["files"][0]
        for files in [[], [dict(file, fileName="different/Cargo.lock")], [file, copy.deepcopy(file)],
                      [dict(file, checksums=[])],
                      [dict(file, checksums=[{"algorithm": "SHA256", "checksumValue": "b" * 64}])],
                      [dict(file, checksums=file["checksums"] * 2)]]:
            with self.subTest(files=files):
                self.spdx["files"] = files
                with self.assertRaisesRegex(ValueError, "Cargo.lock"):
                    self.verify()

    def test_source_lock_includes_the_published_sdk_and_declared_direct_dependencies(self):
        revision = subprocess.check_output(["git", "-C", str(DIRECTORY.parents[1]), "rev-parse", "HEAD"], text=True).strip()
        expected, digest = SCAN.expected_cargo_inventory(revision)
        self.assertIn(RUST_SDK, expected)
        self.assertIn("pkg:cargo/serde_json@1.0.157", expected)
        self.assertIn("pkg:cargo/tokio@1.47.1", expected)
        self.assertNotIn("pkg:cargo/durable-workflow-sample-playground@0.1.0", expected)
        self.assertRegex(digest, r"^[a-f0-9]{64}$")

    def test_rescan_uses_the_attested_lock_after_the_checkout_advances(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            git = ["git", "-C", directory, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                   "-c", "commit.gpgsign=false"]
            subprocess.run(git + ["init", "--quiet"], check=True)
            lock = root / "playground/templates/rust/Cargo.lock"
            lock.parent.mkdir(parents=True)
            script_directory = root / "scripts/ci"
            script_directory.mkdir(parents=True)
            published_lock = b'[[package]]\nname = "demo"\nversion = "1.0"\nsource = "registry+fixture"\n'
            lock.write_bytes(published_lock)
            subprocess.run(git + ["add", str(lock)], check=True)
            subprocess.run(git + ["commit", "--quiet", "-m", "Published"], check=True)
            published = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()

            lock.write_bytes(published_lock.replace(b"1.0", b"2.0"))
            subprocess.run(git + ["commit", "--quiet", "-am", "New lock"], check=True)
            unrelated = subprocess.check_output(git + ["commit-tree", "HEAD^{tree}", "-m", "Unrelated"], text=True).strip()

            with mock.patch.object(SCAN, "DIRECTORY", script_directory):
                self.assertEqual(SCAN.expected_cargo_inventory(published),
                                 ({"pkg:cargo/demo@1.0"}, hashlib.sha256(published_lock).hexdigest()))
                with self.assertRaisesRegex(ValueError, "checked-out history"):
                    SCAN.expected_cargo_inventory(unrelated)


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
