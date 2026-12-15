"""Offline release helper/security checks. These do not execute GitHub, Rust or signing tools."""
import importlib.util
import io
import json
import os
import re
import shutil
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile
ROOT=Path(__file__).resolve().parents[1]
X64,ARM64=0x3E,0xB7
def elf(machine):return b'\x7fELF\x02\x01'+b'\0'*12+machine.to_bytes(2,'little')+b'fixture payload'
def load(name,path):
 s=importlib.util.spec_from_file_location(name,ROOT/path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
r=load('rt','scripts/release-tools.py');pa=load('pa','scripts/pin-actions.py');boot=load('boot','scripts/bootstrap-github.py')
class ReleaseTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'src-tauri').mkdir()
  (self.root/'Cargo.toml').write_text('[workspace.package]\nversion="1.2.3-rc.1"\n')
  (self.root/'src-tauri/tauri.conf.json').write_text('{"version":"1.2.3-rc.1"}')
  (self.root/'.github').mkdir()
  (self.root/'.github/release-policy.json').write_text(json.dumps({'repository':'kc2-io/MPD_Viewer','visibility':'public'}))
  (self.root/'.github/release-scope.json').write_text('{"scope":"full"}')
  self.p=patch.object(r,'ROOT',self.root);self.p.start()
 def tearDown(self):self.p.stop();self.temp.cleanup()
 def test_supported_tags(self):
  for t in ('v0.1.0','v1.2.3-rc.1','v1.2.3-alpha.0','v1.2.3-beta.9'):self.assertEqual(r.parse_tag(t),t[1:])
 def test_reject_unsafe_or_ambiguous_tags(self):
  for t in ('1.0.0','v01.0.0','v1.0.0;echo bad','v1.0.0\n','v1.0.0-rc.01','v1.0.0+build','../../main','v1.2'):
   with self.subTest(t=t),self.assertRaises(ValueError):r.parse_tag(t)
 def test_matching_versions(self):self.assertEqual(r.version(),'1.2.3-rc.1')
 def test_version_mismatch(self):
  (self.root/'src-tauri/tauri.conf.json').write_text('{"version":"1.2.4"}')
  with self.assertRaises(ValueError):r.version()
 def test_missing_lock_stops_release(self):
  with self.assertRaises(ValueError):r.require_lock()
 def test_empty_lock_stops_release(self):
  (self.root/'Cargo.lock').write_text('version=4\n')
  with self.assertRaises(ValueError):r.require_lock()
 def test_untracked_lock_stops_release(self):
  (self.root/'Cargo.lock').write_text('version=4\n[[package]]\nname="a"\nversion="1.0.0"\n')
  with patch.object(r,'run',side_effect=ValueError('untracked')),self.assertRaises(ValueError):r.require_lock()
 def test_disable_is_default(self):
  with patch.dict(os.environ,{},clear=True),self.assertRaisesRegex(ValueError,'disabled'):r.gate()
 def test_unapproved_private_repo_never_releases(self):
  with patch.dict(os.environ,{'RELEASES_ENABLED':'true','REPOSITORY_PRIVATE':'true','GITHUB_REPOSITORY':'kc2-io/MPD_Viewer'},clear=True),self.assertRaisesRegex(ValueError,'visibility'):r.gate()
 def test_approved_public_repository_policy(self):
  r.require_repository_policy('kc2-io/MPD_Viewer',False)
 def test_fork_identity_rejected(self):
  with self.assertRaisesRegex(ValueError,'identity'):r.require_repository_policy('other/MPD_Viewer',False)
 def test_unknown_visibility_rejected(self):
  for value in (None,'false',0):
   with self.subTest(value=value),self.assertRaisesRegex(ValueError,'visibility'):r.require_repository_policy('kc2-io/MPD_Viewer',value)
 def test_missing_event_visibility_rejected(self):
  with patch.dict(os.environ,{'RELEASES_ENABLED':'true','GITHUB_REPOSITORY':'kc2-io/MPD_Viewer'},clear=True),self.assertRaisesRegex(ValueError,'visibility'):r.gate()
 def test_invalid_committed_policy_rejected(self):
  (self.root/'.github/release-policy.json').write_text('{"repository":"kc2-io/MPD_Viewer","visibility":"any"}')
  with self.assertRaisesRegex(ValueError,'policy'):r.release_policy()
 def test_reviewed_public_prerelease_still_checks_tag_ancestry(self):
  env={'RELEASES_ENABLED':'true','REPOSITORY_PRIVATE':'false','GITHUB_REPOSITORY':'kc2-io/MPD_Viewer','GITHUB_EVENT_NAME':'push','GITHUB_REF_TYPE':'tag','RELEASE_TAG':'v1.2.3-rc.1'}
  def git(*args,**kwargs):return 'tag' if args[1]=='cat-file' else 'a'*40
  with patch.dict(os.environ,env,clear=True),patch.object(r,'require_lock'),patch.object(r,'require_release_pins'),patch.object(r,'run',side_effect=git) as run:
   r.gate();run.assert_any_call('git','merge-base','--is-ancestor','HEAD','refs/remotes/origin/main')
 def test_missing_committed_policy_rejected(self):
  (self.root/'.github/release-policy.json').unlink()
  with self.assertRaises(OSError):r.require_repository_policy('kc2-io/MPD_Viewer',False)
 def test_malformed_committed_policy_rejected(self):
  for data in ('null','[]','{}','{broken'):
   with self.subTest(data=data):
    (self.root/'.github/release-policy.json').write_text(data)
    with self.assertRaises(ValueError):r.require_repository_policy('kc2-io/MPD_Viewer',False)
 def test_pr_cannot_sign(self):
  with patch.dict(os.environ,{'RELEASES_ENABLED':'true','REPOSITORY_PRIVATE':'false','GITHUB_REPOSITORY':'kc2-io/MPD_Viewer','GITHUB_EVENT_NAME':'pull_request','GITHUB_REF_TYPE':'branch'},clear=True),self.assertRaisesRegex(ValueError,'pushed'):r.gate()
 def test_stable_needs_its_own_enable(self):
  (self.root/'Cargo.toml').write_text('[workspace.package]\nversion="1.2.3"\n');(self.root/'src-tauri/tauri.conf.json').write_text('{"version":"1.2.3"}')
  env={'RELEASES_ENABLED':'true','REPOSITORY_PRIVATE':'false','GITHUB_REPOSITORY':'kc2-io/MPD_Viewer','GITHUB_EVENT_NAME':'push','GITHUB_REF_TYPE':'tag','RELEASE_TAG':'v1.2.3'}
  with patch.dict(os.environ,env,clear=True),self.assertRaisesRegex(ValueError,'Stable'):r.gate()
 def test_configuration_errors_never_include_values(self):
  with patch.dict(os.environ,{'TOKEN':'not-for-logs'},clear=True):
   with self.assertRaises(ValueError) as e:r.require_env(['TOKEN','MISSING'])
   self.assertNotIn('not-for-logs',str(e.exception));self.assertIn('MISSING',str(e.exception))
 def test_asset_names_unique_and_versioned(self):
  names=r.asset_names('1.2.3-rc.1');self.assertEqual(len(set(names)),9);self.assertTrue(all('v1.2.3-rc.1' in n for n in names))
 def test_sha256(self):
  p=self.root/'a';p.write_bytes(b'abc');self.assertEqual(r.digest(p),'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
 def test_windows_zip_preserves_input_bytes(self):
  p=self.root/'.release-work/windows/mpd-tabber.exe';p.parent.mkdir(parents=True);p.write_bytes(b'TEST FIXTURE NOT A SIGNED EXECUTABLE');(self.root/'LICENSE').write_text('fixture')
  with patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}):r.package_windows()
  with zipfile.ZipFile(r.final_dir()/r.asset_names('1.2.3-rc.1')[0]) as z:self.assertEqual(z.read('MPD_Viewer.exe'),p.read_bytes())
 @staticmethod
 def deb_payload(*members):
  buf=io.BytesIO()
  with tarfile.open(fileobj=buf,mode='w') as t:
   for name,kind,data,mode,target in members:
    info=tarfile.TarInfo(name);info.type=kind;info.mode=mode;info.linkname=target or ''
    info.size=len(data) if kind==tarfile.REGTYPE else 0
    t.addfile(info,io.BytesIO(data) if kind==tarfile.REGTYPE else None)
  return buf.getvalue()
 def linux_fixture(self,machine=ARM64,deb_arch='arm64',deb_machine=None,appimage_machine=None):
  rel=self.root/'target/release';bundle=rel/'bundle';(bundle/'deb').mkdir(parents=True,exist_ok=True);(bundle/'appimage').mkdir(exist_ok=True)
  (rel/'mpd-tabber').write_bytes(elf(machine))
  (bundle/'appimage/mpd.AppImage').write_bytes(elf(machine if appimage_machine is None else appimage_machine))
  (bundle/'deb/mpd.deb').write_bytes(b'deb fixture')
  payload=self.deb_payload(('./usr/',tarfile.DIRTYPE,b'',0o755,None),('./usr/bin/',tarfile.DIRTYPE,b'',0o755,None),
                           ('./usr/bin/mpd-tabber',tarfile.REGTYPE,elf(machine if deb_machine is None else deb_machine),0o755,None))
  return patch.object(r,'read_deb',return_value=(deb_arch,payload))
 def test_linux_refuses_missing_bundle(self):
  rel=self.root/'target/release';rel.mkdir(parents=True);(rel/'mpd-tabber').write_bytes(elf(X64))
  with patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}),self.assertRaisesRegex(ValueError,'exactly one Linux package with suffix .deb'):r.package_linux('Linux-x64')
 def test_linux_rejects_ambiguous_bundle(self):
  with self.linux_fixture(machine=X64,deb_arch='amd64'):
   (self.root/'target/release/bundle/b.deb').write_bytes(b'2')
   with patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}),self.assertRaisesRegex(ValueError,'exactly one Linux package with suffix .deb'):r.package_linux('Linux-x64')
  self.assertEqual(list(r.final_dir().iterdir()),[])
 def test_deb_launcher_must_be_the_only_regular_executable(self):
  arm,x86=elf(ARM64),elf(X64)
  cases={'symlink to x64 binary':[('./usr/lib/mpd/helper',tarfile.REGTYPE,arm,0o755,None),('./usr/lib/mpd/real',tarfile.REGTYPE,x86,0o755,None),('./usr/bin/mpd-tabber',tarfile.SYMTYPE,b'',0o777,'../lib/mpd/real')],
         'hard link launcher':[('./usr/lib/mpd/real',tarfile.REGTYPE,x86,0o755,None),('./usr/bin/mpd-tabber',tarfile.LNKTYPE,b'',0o755,'./usr/lib/mpd/real')],
         'extra usr/bin helper':[('./usr/bin/mpd-tabber',tarfile.REGTYPE,arm,0o755,None),('./usr/bin/helper',tarfile.REGTYPE,arm,0o755,None)],
         'launcher missing':[('./usr/bin/other',tarfile.REGTYPE,arm,0o755,None)],
         'not executable':[('./usr/bin/mpd-tabber',tarfile.REGTYPE,arm,0o644,None)],
         'duplicate launcher':[('./usr/bin/mpd-tabber',tarfile.REGTYPE,arm,0o755,None),('usr/bin/mpd-tabber',tarfile.REGTYPE,arm,0o755,None)]}
  for name,members in cases.items():
   with self.subTest(name),self.linux_fixture() as read:
    read.return_value=('arm64',self.deb_payload(*members))
    with self.assertRaisesRegex(ValueError,'usr/bin'):r.stage_ci_linux_packages('Linux-arm64')
  self.assertFalse((self.root/'.release-assets/ci').exists())
 def test_linux_rejects_unknown_platform(self):
  p=self.root/'target/release/bundle';p.mkdir(parents=True);(p/'a.deb').write_bytes(b'1');(p/'a.AppImage').write_bytes(b'2')
  for platform in (None,'Linux-armhf','Linux','macOS-arm64'):
   with self.subTest(platform=platform),patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}),self.assertRaises(ValueError):r.package_linux(platform)
  self.assertFalse(r.final_dir().exists() and any(r.final_dir().iterdir()))
 def test_full_scope_packages_linux_arm64_under_its_own_names(self):
  with self.linux_fixture(),patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}):r.package_linux('Linux-arm64')
  self.assertEqual(sorted(x.name for x in r.final_dir().iterdir()),['MPD_Viewer-v1.2.3-rc.1-Linux-arm64.AppImage','MPD_Viewer-v1.2.3-rc.1-Linux-arm64.deb'])
  self.assertEqual((r.final_dir()/'MPD_Viewer-v1.2.3-rc.1-Linux-arm64.deb').read_bytes(),b'deb fixture')
 def test_linux_packages_with_wrong_architecture_are_never_staged_or_released(self):
  cases={'x64 build named arm64':dict(machine=X64,deb_arch='amd64'),
         'tested binary is x64':dict(machine=X64,deb_arch='arm64',deb_machine=ARM64,appimage_machine=ARM64),
         'deb control says amd64':dict(deb_arch='amd64'),
         'deb payload is x64':dict(deb_machine=X64),
         'appimage runtime is x64':dict(appimage_machine=X64)}
  for name,kwargs in cases.items():
   with self.subTest(name),self.linux_fixture(**kwargs):
    with patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}),self.assertRaisesRegex(ValueError,'architecture'):r.package_linux('Linux-arm64')
    with self.assertRaisesRegex(ValueError,'architecture'):r.stage_ci_linux_packages('Linux-arm64')
  self.assertEqual(list(r.final_dir().iterdir()),[])
  self.assertFalse((self.root/'.release-assets/ci').exists())
 def test_arm64_packages_cannot_be_named_x64(self):
  with self.linux_fixture(),patch.dict(os.environ,{'RELEASE_VERSION':'1.2.3-rc.1'}),self.assertRaisesRegex(ValueError,'architecture'):r.package_linux('Linux-x64')
 def test_linux_rejects_non_elf_payloads(self):
  with self.linux_fixture():
   (self.root/'target/release/bundle/appimage/mpd.AppImage').write_bytes(b'#!/bin/sh\n')
   with self.assertRaisesRegex(ValueError,'ELF'):r.stage_ci_linux_packages('Linux-arm64')
 def test_linux_deb_without_executable_rejected(self):
  with self.linux_fixture() as read:
   read.return_value=('arm64',self.empty_tar())
   with self.assertRaisesRegex(ValueError,'usr/bin'):r.stage_ci_linux_packages('Linux-arm64')
 @staticmethod
 def empty_tar():
  buf=io.BytesIO()
  with tarfile.open(fileobj=buf,mode='w'):pass
  return buf.getvalue()
 def test_ci_stages_unsigned_linux_packages(self):
  with self.linux_fixture():r.stage_ci_linux_packages('Linux-arm64')
  ci=self.root/'.release-assets/ci'
  self.assertEqual((ci/'MPD_Viewer-Linux-arm64-UNSIGNED.deb').read_bytes(),b'deb fixture')
  self.assertEqual((ci/'MPD_Viewer-Linux-arm64-UNSIGNED.AppImage').read_bytes(),elf(ARM64))
  for platform in (None,'Windows-x64','Linux-armhf'):
   with self.subTest(platform=platform),self.assertRaises(ValueError):r.stage_ci_linux_packages(platform)
 def test_ci_stage_linux_packages_requires_both_bundles(self):
  with self.linux_fixture():
   (self.root/'target/release/bundle/appimage/mpd.AppImage').unlink()
   with self.assertRaisesRegex(ValueError,'AppImage'):r.stage_ci_linux_packages('Linux-arm64')
 def test_ci_artifact_explicitly_unsigned(self):
  p=self.root/'target/release';p.mkdir(parents=True);(p/'mpd-tabber.exe').write_bytes(b'fixture');r.stage_ci('Windows-x64')
  with zipfile.ZipFile(self.root/'.release-assets/ci/MPD_Viewer-Windows-x64-UNSIGNED.zip') as z:self.assertIn(b'UNSIGNED',z.read('READ-ME-FIRST.txt'))
 def test_ci_stages_linux_arm64_binary(self):
  p=self.root/'target/release';p.mkdir(parents=True);(p/'mpd-tabber').write_bytes(b'fixture');r.stage_ci('Linux-arm64')
  with zipfile.ZipFile(self.root/'.release-assets/ci/MPD_Viewer-Linux-arm64-UNSIGNED.zip') as z:self.assertEqual(z.read('MPD_Viewer'),b'fixture')
  with self.assertRaises(ValueError):r.stage_ci('Linux-armhf')
 def test_linux_arm64_built_natively_in_ci_and_release(self):
  for name in ('ci.yml','release.yml'):
   text=(ROOT/'.github/workflows'/name).read_text()
   with self.subTest(workflow=name):
    self.assertIn('- os: ubuntu-22.04-arm'+chr(10)+'            platform: Linux-arm64',text)
  release=(ROOT/'.github/workflows/release.yml').read_text()
  self.assertIn('package-linux --platform "${{ matrix.platform }}"',release)
  self.assertIn('name: internal-native-${{ matrix.platform }}',release)
 def test_raspberry_pi_os_install_gates_ci_and_release(self):
  for name in ('ci.yml','release.yml'):
   text=(ROOT/'.github/workflows'/name).read_text(encoding='utf-8')
   with self.subTest(workflow=name):
    self.assertIn('release: [trixie, bookworm]',text);self.assertIn('runs-on: ubuntu-24.04-arm',text)
    self.assertIn('bash scripts/pi-os-install-test.sh "$RELEASE"',text)
  release=(ROOT/'.github/workflows/release.yml').read_text(encoding='utf-8')
  self.assertIn('needs: [gate, linux]',release);self.assertIn('artifact-ids: ${{ needs.linux.outputs.Linux_arm64 }}',release)
 def test_raspberry_pi_os_images_are_pinned_by_sha256(self):
  text=(ROOT/'scripts/pi-os-install-test.sh').read_text(encoding='utf-8')
  urls=re.findall(r"image_url='([^']+)'",text);hashes=re.findall(r"image_sha256='([^']+)'",text)
  self.assertEqual(len(urls),2);self.assertEqual(len(hashes),2)
  for url in urls:self.assertRegex(url,r'\Ahttps://downloads\.raspberrypi\.com/raspios_(oldstable_)?lite_arm64/images/[^/]+/\d{4}-\d{2}-\d{2}-raspios-(trixie|bookworm)-arm64-lite\.img\.xz\Z')
  for value in hashes:self.assertRegex(value,r'\A[0-9a-f]{64}\Z')
  self.assertIn('sha256sum --check --strict',text);self.assertIn("--proto '=https'",text)
 def publish_allowed(self,scope,**overrides):
  text=(ROOT/'.github/workflows/release.yml').read_text(encoding='utf-8')
  block=text.split(chr(10)+'  publish:'+chr(10),1)[1].split('    runs-on:',1)[0]
  self.assertIn('needs: [gate, build, windows, macos, macos_alpha, linux, pi_os]',block)
  expr=' '.join(block.split('if: >-',1)[1].split()).strip()
  self.assertTrue(expr.startswith('${{') and expr.endswith('}}'));expr=expr[3:-2]
  self.assertRegex(expr,r"\A[\w\s.'()!=&|-]+\Z")
  base={'full':dict(macos='success',macos_alpha='skipped',linux='success',pi_os='success'),
        'multiplatform-alpha':dict(macos='skipped',macos_alpha='success',linux='success',pi_os='success'),
        'windows-alpha':dict(macos='skipped',macos_alpha='skipped',linux='skipped',pi_os='skipped')}[scope]
  results=dict(gate='success',build='success',windows='success',**base);results.update(overrides)
  expr=expr.replace('!cancelled()','True').replace('&&',' and ').replace('||',' or ').replace('needs.gate.outputs.scope',repr(scope))
  expr=re.sub(r'needs\.(\w+)\.result',lambda m:repr(results[m[1]]),expr)
  return eval(expr,{'__builtins__':{}},{})
 def test_publish_requires_raspberry_pi_os_gate_per_scope(self):
  for scope in ('full','multiplatform-alpha','windows-alpha'):
   with self.subTest(scope=scope):self.assertTrue(self.publish_allowed(scope))
  for scope in ('full','multiplatform-alpha'):
   for result in ('failure','skipped','cancelled'):
    with self.subTest(scope=scope,pi_os=result):self.assertFalse(self.publish_allowed(scope,pi_os=result))
  for result in ('success','failure'):
   with self.subTest(scope='windows-alpha',pi_os=result):self.assertFalse(self.publish_allowed('windows-alpha',pi_os=result))
 def test_publish_merges_release_artifacts_without_overwrites(self):
  workflow=(ROOT/'.github/workflows/release.yml').read_text(encoding='utf-8')
  self.assertNotIn('merge-multiple',workflow);self.assertIn('python scripts/release-tools.py merge-release-artifacts',workflow)
  download=self.root/'.release-download'
  for artifact,name in (('release-Linux-arm64','a.deb'),('release-Windows-x64','w.zip')):
   (download/artifact).mkdir(parents=True);(download/artifact/name).write_bytes(name.encode())
  r.merge_release_artifacts()
  final=self.root/'.release-assets/final'
  self.assertEqual(sorted(p.name for p in final.iterdir()),['a.deb','w.zip']);self.assertEqual((final/'a.deb').read_bytes(),b'a.deb')
  with self.assertRaisesRegex(ValueError,'start empty'):r.merge_release_artifacts()
 def test_release_artifact_merge_rejects_duplicates_and_strays(self):
  download=self.root/'.release-download'
  for artifact in ('release-Linux-arm64','release-zzz'):
   (download/artifact).mkdir(parents=True);(download/artifact/'MPD_Viewer-v1-Linux-arm64.deb').write_bytes(artifact.encode())
  with self.assertRaisesRegex(ValueError,'delivered by both release-Linux-arm64 and release-zzz'):r.merge_release_artifacts()
  self.assertEqual(list((self.root/'.release-assets/final').iterdir()),[])
  shutil.rmtree(download);(download/'other').mkdir(parents=True)
  with self.assertRaisesRegex(ValueError,'Unexpected release download entry'):r.merge_release_artifacts()
  shutil.rmtree(download);(download/'release-x'/'nested').mkdir(parents=True)
  with self.assertRaisesRegex(ValueError,'Unexpected entry in release-x'):r.merge_release_artifacts()
  shutil.rmtree(download);download.mkdir()
  with self.assertRaisesRegex(ValueError,'No release artifacts'):r.merge_release_artifacts()
 def test_release_artifacts_are_tested_and_published_by_immutable_id(self):
  text=(ROOT/'.github/workflows/release.yml').read_text(encoding='utf-8')
  self.assertNotIn('pattern: release-',text);self.assertNotIn('name: release-Linux-arm64'+chr(10)+'          path: .pi-os-packages',text)
  self.assertEqual(text.count('        id: upload'+chr(10)),4)
  publish=text.split(chr(10)+'  publish:'+chr(10),1)[1];pi=text.split(chr(10)+'  pi_os:'+chr(10),1)[1].split(chr(10)+'  publish:'+chr(10),1)[0]
  self.assertIn('artifact-ids: ${{ needs.linux.outputs.Linux_arm64 }}',pi);self.assertNotIn('name: release-',pi)
  self.assertLess(publish.index('require-artifact-ids'),publish.index('download-artifact'))
  for platform in ('Windows-x64','macOS-arm64','macOS-x64','Linux-x64','Linux-arm64'):
   with self.subTest(platform=platform):self.assertIn('path: .release-download/release-'+platform,publish)
  self.assertEqual(publish.count('artifact-ids:'),5)
  for key,platform in (('Linux_arm64','Linux-arm64'),('macOS_x64','macOS-x64')):
   self.assertIn(key+": ${{ matrix.platform == '"+platform+"' && steps.upload.outputs.artifact-id || '' }}",text)
 def test_require_artifact_ids_per_scope(self):
  every={'ARTIFACT_ID_Windows_x64':'11','ARTIFACT_ID_macOS_arm64':'12','ARTIFACT_ID_macOS_x64':'13','ARTIFACT_ID_Linux_x64':'14','ARTIFACT_ID_Linux_arm64':'15','PI_OS_TESTED_trixie':'15','PI_OS_TESTED_bookworm':'15'}
  def run(scope,**ids):
   with patch.dict(os.environ,{'RELEASE_SCOPE':scope,**ids},clear=False):
    for key in every:
     if key not in ids:os.environ.pop(key,None)
    r.require_artifact_ids()
  for scope in ('full','multiplatform-alpha'):
   run(scope,**every)
   with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'Missing immutable release artifact ID for Linux-arm64'):run(scope,**{k:v for k,v in every.items() if k!='ARTIFACT_ID_Linux_arm64'})
   for release in ('trixie','bookworm'):
    for value in ('','14','16'):
     with self.subTest(scope=scope,release=release,tested=value),self.assertRaisesRegex(ValueError,'Raspberry Pi OS '+release+' did not pass'):run(scope,**{**every,'PI_OS_TESTED_'+release:value})
   with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'Missing'):run(scope,**{**every,'ARTIFACT_ID_macOS_x64':'abc'})
   with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'same artifact ID'):run(scope,**{**every,'ARTIFACT_ID_Linux_x64':'15'})
  run('windows-alpha',ARTIFACT_ID_Windows_x64='11')
  with self.assertRaisesRegex(ValueError,'Missing immutable release artifact ID for Windows-x64'):run('windows-alpha')
  with self.assertRaisesRegex(ValueError,'Unexpected release artifact ID for Linux-arm64'):run('windows-alpha',ARTIFACT_ID_Windows_x64='11',ARTIFACT_ID_Linux_arm64='15')
  with self.assertRaisesRegex(ValueError,'Unexpected Raspberry Pi OS trixie'):run('windows-alpha',ARTIFACT_ID_Windows_x64='11',PI_OS_TESTED_trixie='15')
  with self.assertRaisesRegex(ValueError,'Unknown release scope'):run('nightly',**every)
 def test_single_scope_release_artifact_merge(self):
  download=self.root/'.release-download/release-Windows-x64';download.mkdir(parents=True)
  (download/'MPD_Viewer-v1-Windows-x64.zip').write_bytes(b'w')
  r.merge_release_artifacts()
  self.assertEqual([p.name for p in (self.root/'.release-assets/final').iterdir()],['MPD_Viewer-v1-Windows-x64.zip'])
 @staticmethod
 def workflow_jobs(name):
  text=(ROOT/'.github/workflows'/name).read_text(encoding='utf-8')
  body=text.split(chr(10)+'jobs:'+chr(10),1)[1]
  parts=re.split(r'(?m)^  ([a-z_]+):\n',body)[1:]
  return dict(zip(parts[0::2],parts[1::2]))
 def test_release_artifact_id_wiring_is_exact_per_platform(self):
  jobs=self.workflow_jobs('release.yml')
  self.assertIn('      artifact-id: ${{ steps.upload.outputs.artifact-id }}',jobs['windows'])
  producers={'macOS-arm64':('macos','macos_alpha'),'macOS-x64':('macos','macos_alpha'),'Linux-x64':('linux',),'Linux-arm64':('linux',)}
  for platform,owners in producers.items():
   key=platform.replace('-','_')
   for job in owners:
    with self.subTest(job=job,platform=platform):
     self.assertIn('      '+key+": ${{ matrix.platform == '"+platform+"' && steps.upload.outputs.artifact-id || '' }}",jobs[job])
  steps=re.split(r'(?m)^      - ',jobs['publish'])
  expected={'Windows-x64':'needs.windows.outputs.artifact-id'}
  for platform,owners in producers.items():
   expected[platform]=' || '.join(f'needs.{job}.outputs.{platform.replace("-","_")}' for job in owners)
  validation=next(s for s in steps if 'require-artifact-ids' in s)
  for platform,expr in expected.items():
   with self.subTest(platform=platform):
    self.assertIn(f'          ARTIFACT_ID_{platform.replace("-","_")}: ${{{{ {expr} }}}}'+chr(10),validation)
    matching=[s for s in steps if f'path: .release-download/release-{platform}'+chr(10) in s]
    self.assertEqual(len(matching),1)
    self.assertIn(f'artifact-ids: ${{{{ {expr} }}}}'+chr(10),matching[0])
    if platform=='Windows-x64':self.assertNotIn('if:',matching[0])
    else:self.assertIn("        if: needs.gate.outputs.scope != 'windows-alpha'"+chr(10),matching[0])
  self.assertIn('artifact-ids: ${{ needs.linux.outputs.Linux_arm64 }}',jobs['pi_os'])
  for release in ('trixie','bookworm'):
   with self.subTest(release=release):
    self.assertIn('      '+release+": ${{ matrix.release == '"+release+"' && steps.tested.outputs.artifact-id || '' }}",jobs['pi_os'])
    self.assertIn('          PI_OS_TESTED_'+release+': ${{ needs.pi_os.outputs.'+release+' }}'+chr(10),validation)
  self.assertLess(jobs['pi_os'].index('bash scripts/pi-os-install-test.sh'),jobs['pi_os'].index('        id: tested'))
 def test_ci_raspberry_pi_os_jobs_use_native_artifact_id(self):
  jobs=self.workflow_jobs('ci.yml')
  self.assertIn("      Linux_arm64: ${{ matrix.platform == 'Linux-arm64' && steps.upload.outputs.artifact-id || '' }}",jobs['native'])
  self.assertIn("needs.native.result != 'skipped'",jobs['pi_os'])
  self.assertIn('        id: upload'+chr(10),jobs['native'])
  self.assertIn('artifact-ids: ${{ needs.native.outputs.Linux_arm64 }}',jobs['pi_os']);self.assertNotIn('name: MPD_Viewer-',jobs['pi_os'])
 def test_action_ref_resolution_is_from_tag(self):
  with patch.object(pa,'api',return_value={'object':{'type':'commit','sha':'a'*40}}) as get:
   self.assertEqual(pa.resolve('actions/checkout','v7'),'a'*40);get.assert_called_once_with('repos/actions/checkout/git/ref/tags/v7')
 def test_annotated_action_tag_peels(self):
  responses=[{'object':{'type':'tag','sha':'b'*40}},{'object':{'type':'commit','sha':'a'*40}}]
  with patch.object(pa,'api',side_effect=responses):self.assertEqual(pa.resolve('actions/checkout','v7'),'a'*40)
 def test_action_rejects_noncommit(self):
  with patch.object(pa,'api',return_value={'object':{'type':'blob','sha':'a'*40}}),self.assertRaises(ValueError):pa.resolve('actions/checkout','v7')
 def test_yaml_workflow_requires_pins(self):
  workflows=self.root/'.github/workflows';workflows.mkdir(parents=True)
  (workflows/'extra.yaml').write_text('steps:\n  - uses: actions/checkout@v7\n')
  with patch.object(pa,'ROOT',self.root),patch('sys.argv',['pin-actions.py','--check']),self.assertRaisesRegex(ValueError,'not pinned'):pa.main()
 def test_unsupported_action_syntax_fails_closed(self):
  workflows=self.root/'.github/workflows';workflows.mkdir(parents=True)
  for line in ('  - uses: "actions/checkout@v7"', '  - uses: actions/checkout/subpath@v7', '  - { uses: actions/checkout@v7 }', '  - "uses": actions/checkout@v7', '  - uses:'):
   with self.subTest(line=line):
    (workflows/'extra.yml').write_text('steps:\n'+line+'\n')
    with patch.object(pa,'ROOT',self.root),patch('sys.argv',['pin-actions.py','--check']),self.assertRaisesRegex(ValueError,'unsupported uses syntax'):pa.main()
 def test_native_ci_has_no_signing_or_oidc(self):
  text=(ROOT/'.github/workflows/ci.yml').read_text();self.assertNotIn('secrets.',text);self.assertNotIn('id-token: write',text);self.assertNotIn('environment:',text)
 def test_release_has_no_unsafe_pr_trigger(self):
  text=(ROOT/'.github/workflows/release.yml').read_text();self.assertNotIn('pull_request_target',text);self.assertNotIn('workflow_run:',text)
 def test_signing_failure_not_ignored(self):
  text=(ROOT/'.github/workflows/release.yml').read_text();self.assertNotIn('continue-on-error',text);self.assertIn('needs: [gate, build, windows, macos, macos_alpha, linux, pi_os]',text);self.assertEqual(text.count("needs.pi_os.result == 'success'"),2);self.assertIn("needs.pi_os.result == 'skipped'",text);self.assertIn("needs.windows.result == 'success'",text);self.assertIn("needs.build.result == 'success'",text);self.assertIn("needs.macos.result == 'skipped'",text);self.assertIn("needs.macos_alpha.result == 'success'",text);self.assertIn("needs.linux.result == 'skipped'",text);self.assertIn('!cancelled()',text)
 def test_only_signer_can_request_oidc(self):
  text=(ROOT/'.github/workflows/release.yml').read_text();self.assertEqual(text.count('id-token: write'),1)
 def test_preserve_import_snapshot(self):
  meta=json.loads((ROOT/'web/parent.mpdviewer.com/SOURCE.json').read_text())
  actual=r.digest(ROOT/'web/parent.mpdviewer.com/index.html')
  self.assertIn(actual,json.dumps(meta))
 def test_no_unsafe_publish_paths(self):
  text=(ROOT/'scripts/release-tools.py').read_text();self.assertIn('--verify-tag',text);self.assertIn('--draft',text);self.assertNotIn('--clobber',text)
 def test_bootstrap_only_private_creation(self):
  text=(ROOT/'scripts/bootstrap-github.py').read_text();self.assertIn("'--private'",text);self.assertNotIn("'--public'",text);self.assertNotIn('gh secret',text)
 def test_no_workflow_deploys_the_parent(self):
  for p in (ROOT/'.github/workflows').glob('*.yml'):
   self.assertNotIn('wrangler',p.read_text());self.assertNotIn('cloudflare',p.read_text())
 def test_publication_rejects_changed_live_visibility(self):
  env={'RELEASE_VERSION':'1.2.3-rc.1','RELEASE_TAG':'v1.2.3-rc.1','GH_REPO':'kc2-io/MPD_Viewer'}
  with patch.dict(os.environ,env,clear=True),patch.object(r,'run',return_value='a'*40),patch.object(r,'gh_json',return_value={'full_name':'kc2-io/MPD_Viewer','private':True}),self.assertRaisesRegex(ValueError,'visibility'):
   r.publish()
 def test_visibility_change_after_upload_leaves_draft_unpublished(self):
  env={'RELEASE_VERSION':'1.2.3-rc.1','RELEASE_TAG':'v1.2.3-rc.1','GH_REPO':'kc2-io/MPD_Viewer'}
  out=r.final_dir()
  for name in r.asset_names('1.2.3-rc.1')[:7]:(out/name).write_bytes(b'fixture binary')
  (self.root/'Cargo.lock').write_bytes(b'fixture lock')
  def command(*args,**kwargs):
   if args[:2]==('git','rev-parse'):return 'a'*40
   if args[:2]==('git','archive'):
    target=next(a.removeprefix('--output=') for a in args if a.startswith('--output='));Path(target).write_bytes(b'fixture source')
   if args[:3]==('gh','release','download'):
    dest=Path(args[args.index('--dir')+1])
    for path in out.iterdir():shutil.copy2(path,dest/path.name)
   return ''
  responses=[{'full_name':'kc2-io/MPD_Viewer','private':False},[],{'full_name':'kc2-io/MPD_Viewer','private':True}]
  with patch.dict(os.environ,env,clear=True),patch.object(r,'run',side_effect=command) as run,patch.object(r,'gh_json',side_effect=responses),patch.object(r,'live_commit',return_value='a'*40):
   with self.assertRaisesRegex(ValueError,'visibility'):r.publish()
   self.assertTrue(any(c.args[:3]==('gh','release','create') for c in run.call_args_list))
   self.assertFalse(any(c.args[:3]==('gh','release','edit') for c in run.call_args_list))
 def alpha_scope(self):
  v='0.1.0-alpha.1'
  (self.root/'Cargo.toml').write_text(f'[workspace.package]\nversion="{v}"\n')
  (self.root/'src-tauri/tauri.conf.json').write_text(json.dumps({'version':v}))
  (self.root/'.github/release-scope.json').write_text('{"scope":"windows-alpha"}')
  return v
 def test_windows_scope_only_accepts_alpha(self):
  self.alpha_scope()
  self.assertEqual(r.release_scope('0.1.0-alpha.1'),'windows-alpha')
  for v in ['0.1.0','0.1.0-beta.1','0.1.0-rc.1','0.1.0-alpha.01','0.1.0-alpha.1+foo']:
   with self.subTest(v=v),self.assertRaises(ValueError):r.release_scope(v)
 def test_release_scope_fails_closed(self):
  for value in ['{}','null','{"scope":"unsigned"}','{"scope":"windows-alpha","extra":true}']:
   (self.root/'.github/release-scope.json').write_text(value)
   with self.subTest(value=value),self.assertRaises(ValueError):r.release_scope('0.1.0-alpha.1')
  (self.root/'.github/release-scope.json').unlink()
  with self.assertRaises(OSError):r.release_scope('0.1.0-alpha.1')
 def multiplatform_alpha_scope(self):
  v='0.1.0-alpha.7'
  (self.root/'Cargo.toml').write_text(f'[workspace.package]\nversion="{v}"\n')
  (self.root/'src-tauri/tauri.conf.json').write_text(json.dumps({'version':v}))
  (self.root/'.github/release-scope.json').write_text('{"scope":"multiplatform-alpha"}')
  return v
 def test_multiplatform_scope_only_accepts_alpha(self):
  self.multiplatform_alpha_scope()
  self.assertEqual(r.release_scope('0.1.0-alpha.7'),'multiplatform-alpha')
  for v in ['0.1.0','0.1.0-beta.1','0.1.0-rc.1','0.1.0-alpha.01','0.1.0-alpha.7+foo']:
   with self.subTest(v=v),self.assertRaises(ValueError):r.release_scope(v)
 def test_multiplatform_alpha_assets_state_unsigned_platforms(self):
  v=self.multiplatform_alpha_scope();names=r.release_assets(v,r.release_scope(v))
  self.assertEqual(names,[f'MPD_Viewer-v{v}-Windows-x64.zip',
                          f'MPD_Viewer-v{v}-macOS-arm64-UNSIGNED.zip',
                          f'MPD_Viewer-v{v}-macOS-x64-UNSIGNED.zip',
                          f'MPD_Viewer-v{v}-Linux-x64-UNSIGNED.deb',
                          f'MPD_Viewer-v{v}-Linux-x64-UNSIGNED.AppImage',
                          f'MPD_Viewer-v{v}-Linux-arm64-UNSIGNED.deb',
                          f'MPD_Viewer-v{v}-Linux-arm64-UNSIGNED.AppImage',
                          f'MPD_Viewer-v{v}-source.zip',f'MPD_Viewer-v{v}-player-sources.zip'])
 def test_unsigned_macos_package_is_alpha_scoped_and_uses_ditto(self):
  v=self.multiplatform_alpha_scope();app=self.root/'target/release/bundle/macos/MPD Viewer.app';app.mkdir(parents=True)
  with patch.dict(os.environ,{'RELEASE_VERSION':v}),patch.object(r.sys,'platform','darwin'),patch.object(r,'run') as run:
   r.package_macos_unsigned('macOS-arm64')
  self.assertEqual(run.call_args.args[:6],('ditto','-c','-k','--keepParent','--sequesterRsrc',str(app)))
  self.assertTrue(str(run.call_args.args[-1]).endswith(f'MPD_Viewer-v{v}-macOS-arm64-UNSIGNED.zip'))
 def test_alpha_has_exact_windows_and_source_set(self):
  v=self.alpha_scope();names=r.release_assets(v,r.release_scope(v))
  self.assertEqual(names,[f'MPD_Viewer-v{v}-Windows-x64.zip',f'MPD_Viewer-v{v}-source.zip',f'MPD_Viewer-v{v}-player-sources.zip'])
  self.assertEqual(r.release_assets('1.2.3-rc.1','full'),r.asset_names('1.2.3-rc.1'))
  with self.assertRaises(ValueError):r.release_assets('1.2.3','windows-alpha')
 def alpha_publish(self,extra=None,missing=False,tamper=False,changed_tag=False,existing=False):
  v=self.alpha_scope();out=r.final_dir()
  if not missing:(out/f'MPD_Viewer-v{v}-Windows-x64.zip').write_bytes(b'SIGNED-BINARY-TEST-FIXTURE')
  if extra:(out/extra).write_bytes(b'unexpected')
  (self.root/'Cargo.lock').write_bytes(b'fixture lock')
  env={'RELEASE_VERSION':v,'RELEASE_TAG':'v'+v,'GH_REPO':'kc2-io/MPD_Viewer'}
  def command(*args,**kwargs):
   if args[:2]==('git','rev-parse'):return 'a'*40
   if args[:2]==('git','archive'):
    target=next(a.removeprefix('--output=') for a in args if a.startswith('--output='));Path(target).write_bytes(b'fixture source')
   if args[:3]==('gh','release','download'):
    dest=Path(args[args.index('--dir')+1])
    for p in out.iterdir():shutil.copy2(p,dest/p.name)
    if tamper:(dest/'BUILD-METADATA.json').write_bytes(b'tampered')
   return ''
  responses=[{'full_name':'kc2-io/MPD_Viewer','private':False},[[{'tag_name':'v'+v}]] if existing else [],{'full_name':'kc2-io/MPD_Viewer','private':False}]
  with patch.dict(os.environ,env,clear=True),patch.object(r,'run',side_effect=command) as run,patch.object(r,'gh_json',side_effect=responses),patch.object(r,'live_commit',side_effect=['a'*40,('b' if changed_tag else 'a')*40]):
   if extra or missing or tamper or changed_tag or existing:
    with self.assertRaises(ValueError):r.publish()
    self.assertFalse(any(c.args[:3]==('gh','release','edit') for c in run.call_args_list))
   else:
    r.publish()
    create=next(c.args for c in run.call_args_list if c.args[:3]==('gh','release','create'))
    self.assertIn('--prerelease',create);self.assertIn('--draft',create);self.assertIn('--verify-tag',create)
    edit=next(c.args for c in run.call_args_list if c.args[:3]==('gh','release','edit'))
    self.assertIn('--latest=false',edit)
    meta=json.loads((out/'BUILD-METADATA.json').read_text())
    self.assertEqual(meta['scope'],'windows-alpha');self.assertEqual(set(meta['signing']),{'windows'})
    self.assertEqual(set(meta['assets']),set(r.release_assets(v,'windows-alpha')))
    self.assertEqual(len(list(out.iterdir())),5)
 def test_full_publication_requires_linux_arm64_packages(self):
  out=r.final_dir()
  for name in r.asset_names('1.2.3-rc.1')[:7]:
   if '-Linux-arm64.' not in name:(out/name).write_bytes(b'fixture binary')
  env={'RELEASE_VERSION':'1.2.3-rc.1','RELEASE_TAG':'v1.2.3-rc.1','GH_REPO':'kc2-io/MPD_Viewer'}
  with patch.dict(os.environ,env,clear=True),patch.object(r,'run',return_value='a'*40) as run,patch.object(r,'gh_json',return_value={'full_name':'kc2-io/MPD_Viewer','private':False}),patch.object(r,'live_commit',return_value='a'*40):
   with self.assertRaisesRegex(ValueError,'incomplete'):r.publish()
  self.assertFalse(any(c.args[:3]==('gh','release','create') for c in run.call_args_list))
 def test_alpha_publication_verified_prerelease_not_latest(self):self.alpha_publish()
 def test_alpha_missing_windows_rejected(self):self.alpha_publish(missing=True)
 def test_alpha_unexpected_macos_rejected(self):self.alpha_publish(extra='MPD_Viewer-v0.1.0-alpha.1-macOS-arm64.dmg')
 def test_alpha_unexpected_unsigned_rejected(self):self.alpha_publish(extra='UNSIGNED.zip')
 def test_alpha_corrupt_download_never_publishes(self):self.alpha_publish(tamper=True)
 def test_alpha_changed_tag_never_publishes(self):self.alpha_publish(changed_tag=True)
 def test_alpha_existing_release_never_overwritten(self):self.alpha_publish(existing=True)
 def test_multiplatform_alpha_packages_linux_as_explicitly_unsigned(self):
  v=self.multiplatform_alpha_scope()
  for platform,machine,arch in (('Linux-x64',X64,'amd64'),('Linux-arm64',ARM64,'arm64')):
   with self.linux_fixture(machine=machine,deb_arch=arch),patch.dict(os.environ,{'RELEASE_VERSION':v}):r.package_linux(platform)
   self.assertEqual((r.final_dir()/f'MPD_Viewer-v{v}-{platform}-UNSIGNED.deb').read_bytes(),b'deb fixture')
   self.assertEqual((r.final_dir()/f'MPD_Viewer-v{v}-{platform}-UNSIGNED.AppImage').read_bytes(),elf(machine))
  self.assertEqual(len(list(r.final_dir().iterdir())),4)
 def test_multiplatform_alpha_publication_records_trust_state(self):
  v=self.multiplatform_alpha_scope();out=r.final_dir()
  for name in r.multiplatform_alpha_asset_names(v)[:7]:(out/name).write_bytes(b'platform fixture')
  (self.root/'Cargo.lock').write_bytes(b'fixture lock')
  env={'RELEASE_VERSION':v,'RELEASE_TAG':'v'+v,'GH_REPO':'kc2-io/MPD_Viewer'}
  def command(*args,**kwargs):
   if args[:2]==('git','rev-parse'):return 'a'*40
   if args[:2]==('git','archive'):
    target=next(a.removeprefix('--output=') for a in args if a.startswith('--output='));Path(target).write_bytes(b'fixture source')
   if args[:3]==('gh','release','download'):
    dest=Path(args[args.index('--dir')+1])
    for p in out.iterdir():shutil.copy2(p,dest/p.name)
   return ''
  responses=[{'full_name':'kc2-io/MPD_Viewer','private':False},[],{'full_name':'kc2-io/MPD_Viewer','private':False}]
  with patch.dict(os.environ,env,clear=True),patch.object(r,'run',side_effect=command) as run,patch.object(r,'gh_json',side_effect=responses),patch.object(r,'live_commit',return_value='a'*40):r.publish()
  meta=json.loads((out/'BUILD-METADATA.json').read_text())
  self.assertEqual(meta['scope'],'multiplatform-alpha')
  self.assertIn('UNSIGNED',meta['signing']['macos']);self.assertIn('No OS-native signature',meta['signing']['linux'])
  self.assertEqual(set(meta['assets']),set(r.multiplatform_alpha_asset_names(v)))
  self.assertEqual(len(list(out.iterdir())),11)
  self.assertIn('UNSIGNED',(self.root/'.release-work/notes.md').read_text())
  create=next(c.args for c in run.call_args_list if c.args[:3]==('gh','release','create'))
  self.assertIn('--prerelease',create)

if __name__=='__main__':unittest.main(verbosity=2)
