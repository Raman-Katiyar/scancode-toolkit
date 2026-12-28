# -*- coding: utf-8 -*-
#
# Copyright (c) nexB Inc. and others. All rights reserved.
# ScanCode is a trademark of nexB Inc.
# SPDX-License-Identifier: Apache-2.0
# See http://www.apache.org/licenses/LICENSE-2.0 for the license text.
# See https://github.com/nexB/scancode-toolkit for support or download.
# See https://aboutcode.org for more information about nexB OSS projects.
#


import io
import re

from packageurl import PackageURL

from packagedcode import models

"""
Collect package data from Paket dependency and lock files.

Paket is a dependency manager for .NET and F# projects. A
``paket.dependencies`` file declares the direct dependencies of a
solution, grouped optionally in named ``group`` sections, as lines such
as ``nuget Newtonsoft.Json ~> 13.0``, ``github forki/FsUnit FsUnit.fs``
or ``http http://example.com/file.fs``. NuGet sources are declared with
``source`` lines and target frameworks with ``framework:`` lines.

The ``paket.lock`` file records the exact resolved version of every
direct and transitive dependency. It is organised in ``NUGET``,
``GITHUB``, ``GIT`` and ``HTTP`` sections (optionally inside named
``GROUP`` sections), where each resolved package is listed with its
version in parentheses and its own dependencies indented below it, for
example::

    NUGET
      remote: https://api.nuget.org/v3/index.json
        Newtonsoft.Json (13.0.3)
        FSharp.Core (6.0.0)
          System.ValueTuple (>= 4.5.0)

See https://fsprojects.github.io/Paket/dependencies-file.html and
https://fsprojects.github.io/Paket/lock-file.html
"""


class BasePaketHandler(models.DatafileHandler):
    default_package_type = 'nuget'
    default_primary_language = 'F#'
    documentation_url = 'https://fsprojects.github.io/Paket/dependencies-file.html'


class PaketDependenciesHandler(BasePaketHandler):
    datasource_id = 'paket_dependencies'
    path_patterns = ('*/paket.dependencies',)
    description = 'Paket paket.dependencies file'

    @classmethod
    def parse(cls, location, package_only=False):
        dependencies, extra_data = parse_paket_dependencies(location)
        if not dependencies and not extra_data:
            return

        package_data = dict(
            datasource_id=cls.datasource_id,
            type=cls.default_package_type,
            primary_language=cls.default_primary_language,
            dependencies=dependencies,
            extra_data=extra_data,
        )
        yield models.PackageData.from_data(package_data, package_only)


class PaketLockHandler(BasePaketHandler):
    datasource_id = 'paket_lock'
    path_patterns = ('*/paket.lock',)
    description = 'Paket paket.lock lockfile'
    documentation_url = 'https://fsprojects.github.io/Paket/lock-file.html'

    @classmethod
    def parse(cls, location, package_only=False):
        dependencies, extra_data = parse_paket_lock(location)
        if not dependencies and not extra_data:
            return

        package_data = dict(
            datasource_id=cls.datasource_id,
            type=cls.default_package_type,
            primary_language=cls.default_primary_language,
            dependencies=dependencies,
            extra_data=extra_data,
        )
        yield models.PackageData.from_data(package_data, package_only)


# A version requirement in a paket.dependencies file is made of an
# optional operator and a version, possibly combined with further
# constraints, as in ``>= 1.0 < 2.0`` or ``~> 3.4``. Anything after the
# requirement is a per-package option such as ``framework: net8.0`` or
# the ``prerelease`` flag.
REQUIREMENT_TOKEN = re.compile(
    r'^(==|>=|<=|>|<|~>|!=)?\s*'
    r'[0-9][0-9A-Za-z.+-]*$'
)
OPERATORS = ('==', '>=', '<=', '>', '<', '~>', '!=')


def parse_paket_dependencies(location):
    """
    Return a ``(dependencies, extra_data)`` tuple parsed from the
    ``paket.dependencies`` file at ``location``.
    """
    dependencies = []
    sources = []
    frameworks = []
    groups = []
    group = None
    source = None

    for line in read_lines(location):
        stripped = strip_comment(line).strip()
        if not stripped:
            continue

        keyword, _, rest = stripped.partition(' ')
        keyword = keyword.lower()
        rest = rest.strip()

        if keyword == 'group' and rest:
            group = rest.split()[0]
            if group not in groups:
                groups.append(group)
            source = None
        elif keyword == 'source' and rest:
            source = rest.split()[0]
            if source not in sources:
                sources.append(source)
        elif keyword.startswith('framework:'):
            value = stripped.split(':', 1)[1].strip()
            for framework in value.split(','):
                framework = framework.strip()
                if framework and framework not in frameworks:
                    frameworks.append(framework)
        elif keyword in ('nuget', 'clitool') and rest:
            dependency = nuget_dependency(rest, group=group, source=source)
            if dependency:
                dependencies.append(dependency)
        elif keyword in ('github', 'gist', 'git', 'http') and rest:
            dependency = file_dependency(keyword, rest, group=group)
            if dependency:
                dependencies.append(dependency)

    extra_data = {}
    if sources:
        extra_data['sources'] = sources
    if frameworks:
        extra_data['frameworks'] = frameworks
    if groups:
        extra_data['groups'] = groups
    return dependencies, extra_data


def nuget_dependency(rest, group=None, source=None):
    """
    Return a DependentPackage for the part of a ``nuget`` or ``clitool``
    line after the keyword, such as ``Newtonsoft.Json ~> 13.0`` or
    ``FSharp.Core >= 6.0 framework: net8.0``, or None.
    """
    tokens = rest.split()
    if not tokens:
        return None
    name = tokens[0]

    requirement_tokens = []
    options = {}
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in OPERATORS and index + 1 < len(tokens):
            requirement_tokens.append(token + ' ' + tokens[index + 1])
            index += 2
        elif REQUIREMENT_TOKEN.match(token):
            requirement_tokens.append(token)
            index += 1
        elif token.endswith(':') and index + 1 < len(tokens):
            # A per-package option such as ``framework: net8.0`` or
            # ``copy_local: true``; its value may be a comma-separated
            # list spanning several tokens.
            value_tokens = [tokens[index + 1]]
            index += 2
            while index < len(tokens) and value_tokens[-1].endswith(','):
                value_tokens.append(tokens[index])
                index += 1
            options[token.rstrip(':')] = ' '.join(value_tokens)
        elif ':' in token:
            key, _, value = token.partition(':')
            options[key] = value
            index += 1
        else:
            # A flag such as ``prerelease``.
            options[token] = True
            index += 1

    requirement = ' '.join(requirement_tokens) or None
    version = pinned_version(requirement)

    extra_data = {}
    if source:
        extra_data['source'] = source
    if options:
        extra_data['options'] = options

    return models.DependentPackage(
        purl=PackageURL(type='nuget', name=name, version=version).to_string(),
        extracted_requirement=requirement,
        scope=group or 'dependencies',
        is_runtime=True,
        is_optional=False,
        is_pinned=bool(version),
        is_direct=True,
        extra_data=extra_data or None,
    )


def pinned_version(requirement):
    """
    Return the exact version pinned by a ``requirement`` such as
    ``== 13.0.3`` or a bare ``13.0.3``, or None for a version range.
    """
    if not requirement:
        return None
    if requirement.startswith('== '):
        version = requirement[3:].strip()
        return version if ' ' not in version else None
    if ' ' not in requirement and requirement[0].isdigit():
        return requirement
    return None


def file_dependency(keyword, rest, group=None):
    """
    Return a DependentPackage for a ``github``, ``gist``, ``git`` or
    ``http`` line, which reference individual files rather than NuGet
    packages, or None.
    """
    tokens = rest.split()
    if not tokens:
        return None
    target = tokens[0]
    extra_data = {'source_type': keyword}
    if len(tokens) > 1:
        extra_data['file'] = tokens[1]
    if len(tokens) > 2:
        extra_data['options'] = tokens[2:]

    if keyword == 'github' and '/' in target:
        namespace, _, name = target.partition('/')
        purl = PackageURL(type='github', namespace=namespace, name=name)
    elif keyword == 'git':
        purl = PackageURL(type='generic', name=target.rstrip('/').rsplit('/', 1)[-1])
        extra_data['url'] = target
    else:
        purl = PackageURL(
            type='generic', name=target.rstrip('/').rsplit('/', 1)[-1]
        )
        extra_data['url'] = target

    return models.DependentPackage(
        purl=purl.to_string(),
        extracted_requirement=None,
        scope=group or 'dependencies',
        is_runtime=True,
        is_optional=False,
        is_pinned=False,
        is_direct=True,
        extra_data=extra_data,
    )


# A resolved package in a paket.lock file, such as
# ``Newtonsoft.Json (13.0.3)`` or, for a transitive requirement,
# ``System.ValueTuple (>= 4.5.0)``, optionally followed by options
# after a `` - `` separator, as in ``- restriction: == net8.0``.
LOCK_PACKAGE = re.compile(
    r'^(?P<name>\S+)\s+\((?P<version>[^)]+)\)'
    r'(?:\s+-\s+(?P<options>.*))?$'
)

LOCK_SECTIONS = ('NUGET', 'GITHUB', 'GIT', 'HTTP')


def parse_paket_lock(location):
    """
    Return a ``(dependencies, extra_data)`` tuple parsed from the
    ``paket.lock`` file at ``location``.

    Resolved packages are listed at one indentation level and their own
    dependencies indented further below them. The lock file does not
    distinguish direct from transitive dependencies, so every resolved
    package is reported with ``is_direct`` unset and its requirements
    recorded in its extra data.
    """
    dependencies = []
    remotes = []
    groups = []
    group = None
    section = None
    remote = None
    current = None
    current_indent = None

    for line in read_lines(location):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(' '))
        stripped = line.strip()

        if indent == 0 or stripped in LOCK_SECTIONS or stripped.startswith('GROUP '):
            current = None
            current_indent = None
            if stripped.startswith('GROUP '):
                group = stripped[len('GROUP '):].strip()
                if group and group not in groups:
                    groups.append(group)
                section = None
                remote = None
            elif stripped in LOCK_SECTIONS:
                section = stripped
                remote = None
            else:
                # A top-level setting such as ``STORAGE: NONE`` or
                # ``RESTRICTION: || (== net8.0)``.
                section = None
            continue

        if stripped.startswith('remote:'):
            remote = stripped[len('remote:'):].strip()
            if remote and remote not in remotes:
                remotes.append(remote)
            current = None
            current_indent = None
            continue

        match = LOCK_PACKAGE.match(stripped)
        if not match or section is None:
            continue

        name = match.group('name')
        version = match.group('version').strip()
        options = match.group('options')

        if current is not None and indent > current_indent:
            # A dependency of the resolved package above it.
            requirement = f'{name} ({version})'
            if options:
                requirement += f' - {options}'
            extra_data = dict(current.extra_data or {})
            extra_data.setdefault('dependencies', []).append(requirement)
            current.extra_data = extra_data
            continue

        current = locked_dependency(
            section=section,
            name=name,
            version=version,
            options=options,
            group=group,
            remote=remote,
        )
        current_indent = indent
        if current:
            dependencies.append(current)

    extra_data = {}
    if remotes:
        extra_data['remotes'] = remotes
    if groups:
        extra_data['groups'] = groups
    return dependencies, extra_data


def locked_dependency(section, name, version, options, group, remote):
    """
    Return a DependentPackage for one resolved package of a
    ``paket.lock`` section, or None.
    """
    extra_data = {}
    if remote:
        extra_data['remote'] = remote
    if options:
        extra_data['options'] = options

    if section == 'NUGET':
        purl = PackageURL(type='nuget', name=name, version=version)
        resolved_package = dict(type='nuget', name=name, version=version)
    elif section == 'GITHUB' and remote and '/' in remote:
        namespace, _, repo = remote.partition('/')
        purl = PackageURL(
            type='github', namespace=namespace, name=repo, version=version
        )
        resolved_package = dict(
            type='github', namespace=namespace, name=repo, version=version
        )
        extra_data['file'] = name
    else:
        purl = PackageURL(type='generic', name=name, version=version)
        resolved_package = dict(type='generic', name=name, version=version)
        extra_data['source_type'] = section.lower()

    return models.DependentPackage(
        purl=purl.to_string(),
        extracted_requirement=version,
        scope=group or 'dependencies',
        is_runtime=True,
        is_optional=False,
        is_pinned=True,
        is_direct=False,
        resolved_package=resolved_package,
        extra_data=extra_data or None,
    )


def read_lines(location):
    with io.open(location, encoding='utf-8', errors='replace') as loc:
        return loc.read().splitlines()


def strip_comment(line):
    """
    Return ``line`` without a trailing ``//`` or ``#`` comment. A ``#``
    or ``//`` inside a URL is not a comment, so only a comment marker
    at the start of the line or preceded by whitespace is stripped.
    """
    stripped = line.lstrip()
    if stripped.startswith('//') or stripped.startswith('#'):
        return ''
    for marker in (' //', ' #'):
        index = line.find(marker)
        if index != -1:
            line = line[:index]
    return line
