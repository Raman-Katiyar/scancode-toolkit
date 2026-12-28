# -*- coding: utf-8 -*-
#
# Copyright (c) nexB Inc. and others. All rights reserved.
# ScanCode is a trademark of nexB Inc.
# SPDX-License-Identifier: Apache-2.0
# See http://www.apache.org/licenses/LICENSE-2.0 for the license text.
# See https://github.com/nexB/scancode-toolkit for support or download.
# See https://aboutcode.org for more information about nexB OSS projects.
#

import os.path

from packagedcode import paket
from packages_test_utils import PackageTester
from scancode_config import REGEN_TEST_FIXTURES

test_data_dir = os.path.join(os.path.dirname(__file__), 'data')


class TestPaket(PackageTester):
    test_data_dir = test_data_dir

    def test_paket_dependencies_is_package_data_file(self):
        test_file = self.get_test_loc('paket/paket.dependencies')
        assert paket.PaketDependenciesHandler.is_datafile(test_file)

    def test_paket_lock_is_package_data_file(self):
        test_file = self.get_test_loc('paket/paket.lock')
        assert paket.PaketLockHandler.is_datafile(test_file)

    def test_parse_paket_dependencies(self):
        test_loc = self.get_test_loc('paket/paket.dependencies')
        expected_loc = self.get_test_loc(
            'paket/paket.dependencies-expected.json'
        )
        package_data = paket.PaketDependenciesHandler.parse(test_loc)
        self.check_packages_data(
            package_data, expected_loc, regen=REGEN_TEST_FIXTURES
        )

    def test_parse_paket_lock(self):
        test_loc = self.get_test_loc('paket/paket.lock')
        expected_loc = self.get_test_loc('paket/paket.lock-expected.json')
        package_data = paket.PaketLockHandler.parse(test_loc)
        self.check_packages_data(
            package_data, expected_loc, regen=REGEN_TEST_FIXTURES
        )


def test_nuget_dependency_requirement_and_options():
    dependency = paket.nuget_dependency(
        'Newtonsoft.Json >= 10.0.3 < 14.0 redirects: force'
    )
    assert dependency.purl == 'pkg:nuget/Newtonsoft.Json'
    assert dependency.extracted_requirement == '>= 10.0.3 < 14.0'
    assert dependency.is_pinned is False
    assert dependency.extra_data == {'options': {'redirects': 'force'}}


def test_nuget_dependency_pinned_and_prerelease():
    dependency = paket.nuget_dependency('FSharp.Core == 6.0.7')
    assert dependency.purl == 'pkg:nuget/FSharp.Core@6.0.7'
    assert dependency.is_pinned is True

    dependency = paket.nuget_dependency('xunit prerelease')
    assert dependency.extracted_requirement is None
    assert dependency.extra_data == {'options': {'prerelease': True}}


def test_pinned_version():
    assert paket.pinned_version('== 13.0.3') == '13.0.3'
    assert paket.pinned_version('13.0.3') == '13.0.3'
    assert paket.pinned_version('~> 13.0') is None
    assert paket.pinned_version('>= 13.0') is None
    assert paket.pinned_version(None) is None


def test_strip_comment_keeps_urls():
    assert paket.strip_comment('source https://nuget.org/api/v2') == (
        'source https://nuget.org/api/v2'
    )
    assert paket.strip_comment('// a comment') == ''
    assert paket.strip_comment('# a comment') == ''
    assert paket.strip_comment('nuget FAKE // a comment') == 'nuget FAKE'
