"""Tests for lib/manager: 7th Heaven's settings, profiles, library, catalogs and packages.

    python3 -m unittest discover -s tests
"""
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import catalog, iro, library, package, paths, workshop  # noqa: E402
from manager.model import (InstalledItem, InstalledVersion, Profile, ProfileItem, ProfileSetting, Requirement,
                           number)  # noqa: E402

SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <AppLanguage>en</AppLanguage>
  <SubscribedUrls>
    <string>iros://Url/https$example.com/a.xml</string>
  </SubscribedUrls>
  <ExtraFolders>
    <string>music</string>
    <string>shaders</string>
  </ExtraFolders>
  <Subscriptions>
    <Subscription>
      <FailureCount>0</FailureCount>
      <Url>iros://Url/https$example.com/a.xml</Url>
      <Name>Example</Name>
    </Subscription>
  </Subscriptions>
  <LibraryLocation>C:\\7thDroid\\mods</LibraryLocation>
  <FF7Exe>C:\\FINAL FANTASY VII\\ff7\\workingdir\\ff7_en.exe</FF7Exe>
  <FF7InstalledVersion>SteamReRelease</FF7InstalledVersion>
  <FFNxUpdateChannel>Stable</FFNxUpdateChannel>
  <AppUpdateChannel>Stable</AppUpdateChannel>
  <Options>
    <GeneralOptions>AutoSortMods</GeneralOptions>
  </Options>
  <CurrentProfile>Default</CurrentProfile>
  <GameLaunchSettings>
    <SelectedGameLanguage>en</SelectedGameLanguage>
  </GameLaunchSettings>
  <SomethingNew>kept</SomethingNew>
</Settings>
"""

MOD_XML = """<?xml version="1.0" encoding="utf-8"?>
<ModInfo>
  <ID>8db9ba1a-99ec-4d07-9341-8f87e4ab07e7</ID>
  <Name>Example Mod</Name>
  <Author>Example Author</Author>
  <Version>1.2</Version>
  <Description>An example.</Description>
  <ReleaseNotes>First release.</ReleaseNotes>
  <ReleaseDate>2026-10-03</ReleaseDate>
  <Category>Gameplay</Category>
  <Link>https://example.com/mod</Link>
  <PreviewFile>preview.png</PreviewFile>
  <GameLanguage>EN</GameLanguage>
  <GameLanguage>FR</GameLanguage>
  <ConfigOption>
    <Name>High resolution</Name>
    <ID>HighRes</ID>
    <Type>Bool</Type>
    <Default>1</Default>
    <Description>Use the high resolution assets.</Description>
  </ConfigOption>
  <ConfigOption>
    <Name>Battle color</Name>
    <ID>BattleColor</ID>
    <Type>List</Type>
    <Default>0</Default>
    <Description>Choose a color.</Description>
    <Option Value="0" Name="Original" />
    <Option Value="1" Name="Blue" PreviewFile="blue.png" />
  </ConfigOption>
  <ModFolder Folder="optional" />
  <LoadLibrary>lib/example.dll</LoadLibrary>
  <Variable Name="Time">byte:0xDC08EB</Variable>
  <OrderConstraints>
    <Before>bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66</Before>
    <After>c8234df3-ff27-4df4-8cb2-70e7bb021d78</After>
  </OrderConstraints>
</ModInfo>
"""

CATALOG = """<?xml version="1.0"?>
<Catalog Name="Example Catalog" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Mods>
    <Mod>
      <ID>8db9ba1a-99ec-4d07-9341-8f87e4ab07e7</ID>
      <Author>Example Author</Author>
      <Link>https://example.com/mod</Link>
      <LatestVersion>
        <Link>iros://Url/https$example.com/mod.iro</Link>
        <Link>iros://ExternalUrl/</Link>
        <ApplyPatch>iros://Url/https$example.com/mod.irop</ApplyPatch>
        <Version>1.2</Version>
        <ReleaseDate>2026-10-03</ReleaseDate>
        <PreviewImage>https://example.com/preview.png</PreviewImage>
        <DownloadSize>2048</DownloadSize>
        <CompatibleGameVersions>All</CompatibleGameVersions>
        <ReleaseNotes>Notes.</ReleaseNotes>
      </LatestVersion>
      <MetaVersion>4</MetaVersion>
      <Name>Example Mod</Name>
      <Description>An example.</Description>
      <Category>Gameplay</Category>
      <Tags><string>Gameplay</string><string>Example</string></Tags>
      <GameLanguage>EN, FR</GameLanguage>
      <Patch VerFrom="1.0,1.1" VerTo="1.2" DownloadSize="100">iros://Url/https$example.com/p.irop</Patch>
      <Requirement>
        <Description>Another mod</Description>
        <ModID>bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66</ModID>
      </Requirement>
    </Mod>
  </Mods>
</Catalog>
"""


def make_iro(path, files, compress=False):
    """Write a minimal .iro with the same layout IrosArc reads."""
    version = 0x10002
    entries, payload = [], []
    def entry_size(name):
        return 4 + len(name.encode("utf-16-le")) + 4 + 8 + 4
    data_start = 16 + 4 + sum(entry_size(name) for name in files)
    offset = data_start
    for name, data in files.items():
        flags = 0
        stored = data
        if compress:
            import lzma
            raw = lzma.compress(data, format=lzma.FORMAT_ALONE)
            stored = struct.pack("<ii", len(data), 5) + raw[:5] + raw[13:]
            flags = 2
        entries.append((name, flags, offset, len(stored)))
        payload.append(stored)
        offset += len(stored)
    with open(path, "wb") as f:
        f.write(struct.pack("<iiii", iro.SIG, version, 0, 16))
        f.write(struct.pack("<i", len(entries)))
        for name, flags, off, length in entries:
            encoded = name.encode("utf-16-le")
            f.write(struct.pack("<HH", 20 + len(encoded), len(encoded)))
            f.write(encoded)
            f.write(struct.pack("<i", flags))
            f.write(struct.pack("<q", off))
            f.write(struct.pack("<i", length))
        for data in payload:
            f.write(data)


def folder_mod(root, name="Example Mod", version="1.0", mod_id="8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"):
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "mod.xml"), "w", encoding="utf-8") as f:
        f.write(MOD_XML.replace("Example Mod", name).replace("<Version>1.2</Version>", "<Version>%s</Version>" % version)
                .replace("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", mod_id))
    return root


class PathTest(unittest.TestCase):
    def test_windows_paths(self):
        drive = "/prefix/pfx/drive_c"
        self.assertEqual(paths.windows_to_linux(r"C:\7th Heaven\mods", drive), "/prefix/pfx/drive_c/7th Heaven/mods")
        self.assertEqual(paths.windows_to_linux(r"Z:\home\user\game", drive), "/home/user/game")
        self.assertIsNone(paths.windows_to_linux(r"Q:\nope", drive))
        self.assertIsNone(paths.windows_to_linux("not a path", drive))

    def test_linux_paths(self):
        drive = "/prefix/pfx/drive_c"
        self.assertEqual(paths.linux_to_windows("/prefix/pfx/drive_c/FINAL FANTASY VII/ff7_en.exe", drive),
                         r"C:\FINAL FANTASY VII\ff7_en.exe")
        self.assertEqual(paths.linux_to_windows("/home/user/game", drive), r"Z:\home\user\game")

    def test_game_folder_prefers_workingdir(self):
        with tempfile.TemporaryDirectory() as d:
            drive = os.path.join(d, "pfx", "drive_c")
            game = os.path.join(drive, "FINAL FANTASY VII")
            os.makedirs(os.path.join(game, "ff7", "workingdir"))
            open(os.path.join(game, "ff7", "workingdir", "ff7_en.exe"), "w").close()
            self.assertEqual(paths.game_folder(r"C:\FINAL FANTASY VII\FFVII.exe", drive),
                             os.path.join(game, "ff7", "workingdir"))


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "settings.xml")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(SETTINGS)
        self.settings = workshop.Settings.load(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_reads_7th_heaven_settings(self):
        s = self.settings
        self.assertEqual(s.library_location, r"C:\7thDroid\mods")
        self.assertEqual(s.ff7_version, "SteamReRelease")
        self.assertEqual(s.current_profile, "Default")
        self.assertEqual(s.extra_folders, ["music", "shaders"])
        self.assertEqual(s.options, ["AutoSortMods"])
        self.assertEqual([sub.name for sub in s.subscriptions], ["Example"])
        self.assertEqual(s.game_launch_settings["SelectedGameLanguage"], "en")

    def test_save_keeps_unknown_elements_and_changes_values(self):
        self.settings.set_current_profile("Other")
        self.settings.set_library_location(r"C:\mods")
        self.settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual(again.current_profile, "Other")
        self.assertEqual(again.library_location, r"C:\mods")
        self.assertEqual(again.root.findtext("SomethingNew"), "kept")
        with open(self.path, encoding="utf-8") as f:
            self.assertIn("SomethingNew", f.read())

    def test_game_launch_values_are_written_in_place_and_kept(self):
        self.settings.set_game_launch_value("SelectedGameLanguage", "fr")
        self.settings.set_game_launch_value("InGameConfigOption", "custom.cfg")
        self.settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual(again.game_launch_settings["SelectedGameLanguage"], "fr")
        self.assertEqual(again.game_launch_settings["InGameConfigOption"], "custom.cfg")
        self.assertEqual(again.game_launch_settings["SelectedGameLanguage"], "fr")
        self.assertEqual(again.root.findtext("SomethingNew"), "kept")
        wrapper = again.root.find("GameLaunchSettings")
        self.assertEqual(wrapper.findtext("SelectedGameLanguage"), "fr")

    def test_missing_game_launch_settings_are_created(self):
        wrapper = self.settings.root.find("GameLaunchSettings")
        self.settings.root.remove(wrapper)
        self.settings.set_game_launch_value("SelectedGameLanguage", "de")
        self.settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual(again.game_launch_settings["SelectedGameLanguage"], "de")
        self.assertIsNotNone(again.root.find("GameLaunchSettings"))

    def test_subscriptions_round_trip(self):
        from manager.model import Subscription
        self.settings.set_subscriptions([Subscription(name="New", url="iros://Url/https$example.com/b.xml")])
        self.settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual([(s.name, s.url) for s in again.subscriptions],
                         [("New", "iros://Url/https$example.com/b.xml")])


class ProfileTest(unittest.TestCase):
    def test_write_and_read_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Default.xml")
            profile = Profile(name="Default", items=[
                ProfileItem("id-a", "A", "Gameplay", True,
                            [ProfileSetting("HighRes", 1)]),
                ProfileItem("id-b", "B", "", False, []),
            ])
            workshop.write_profile(profile, path)
            again = workshop.parse_profile(path, "Default")
            self.assertEqual(again.name, "Default")
            self.assertEqual([(i.mod_id, i.name, i.active) for i in again.items],
                             [("id-a", "A", True), ("id-b", "B", False)])
            self.assertEqual([(s.id, s.value) for s in again.items[0].settings], [("HighRes", 1)])
            self.assertEqual([i.mod_id for i in again.active_items], ["id-a"])

    def test_empty_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Empty.xml")
            workshop.write_profile(Profile(name="Empty"), path)
            again = workshop.parse_profile(path)
            self.assertEqual(again.items, [])


class WorkshopProfileTest(unittest.TestCase):
    """Selecting, creating and deleting profiles in 7th Heaven's workshop."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "7thWorkshop")
        self.profiles = os.path.join(self.workshop_dir, "profiles")
        os.makedirs(self.profiles)
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS)
        self.write_profile("Default", "id-a")
        self.write_profile("Other", "id-b")

    def tearDown(self):
        self.dir.cleanup()

    def write_profile(self, name, mod_id):
        workshop.write_profile(Profile(name=name, items=[
            ProfileItem(mod_id, name + " mod", "Gameplay", True, [ProfileSetting("HighRes", 1)]),
        ]), os.path.join(self.profiles, name + ".xml"))

    def read_settings(self):
        return workshop.Settings.load(os.path.join(self.workshop_dir, "settings.xml"))

    def read_bytes(self, name):
        with open(os.path.join(self.profiles, name + ".xml"), "rb") as f:
            return f.read()

    def test_select_profile_writes_current_and_keeps_the_rest(self):
        before = {name: self.read_bytes(name) for name in ("Default", "Other")}
        tags = [child.tag for child in self.read_settings().root]
        w = workshop.Workshop(self.cd).load()
        self.assertEqual(w.select_profile("Other"), "Other")
        again = self.read_settings()
        self.assertEqual(again.current_profile, "Other")
        self.assertEqual(again.root.findtext("SomethingNew"), "kept")
        self.assertEqual([child.tag for child in again.root], tags)
        self.assertEqual({name: self.read_bytes(name) for name in before}, before)

    def test_select_is_case_insensitive_and_does_not_rewrite_needlessly(self):
        w = workshop.Workshop(self.cd).load()
        self.assertEqual(w.select_profile("other"), "Other")
        self.assertEqual(self.read_settings().current_profile, "Other")
        mtime = os.stat(os.path.join(self.workshop_dir, "settings.xml")).st_mtime_ns
        w = workshop.Workshop(self.cd).load()
        self.assertEqual(w.select_profile("Other"), "Other")
        self.assertEqual(os.stat(os.path.join(self.workshop_dir, "settings.xml")).st_mtime_ns, mtime)

    def test_select_missing_profile_fails(self):
        w = workshop.Workshop(self.cd).load()
        with self.assertRaises(workshop.WorkshopError):
            w.select_profile("Nope")
        self.assertEqual(self.read_settings().current_profile, "Default")

    def test_select_refuses_unsafe_names(self):
        w = workshop.Workshop(self.cd).load()
        for name in ("", "   ", "../Default", "a/b", "a\\b", "bad:*", "CON", "A.", "Default.xml"):
            with self.subTest(name=name), self.assertRaises(workshop.WorkshopError):
                w.select_profile(name)
        self.assertEqual(self.read_settings().current_profile, "Default")

    def test_create_profile_writes_a_minimal_profile(self):
        w = workshop.Workshop(self.cd).load()
        self.assertEqual(w.create_profile("New"), "New")
        path = os.path.join(self.profiles, "New.xml")
        self.assertTrue(os.path.isfile(path))
        profile = workshop.parse_profile(path)
        self.assertEqual(profile.items, [])
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("<Profile", text)
        self.assertIn("<Items />", text)
        self.assertIn("New", w.profile_names())

    def test_create_refuses_existing_and_unsafe_names(self):
        w = workshop.Workshop(self.cd).load()
        before = sorted(os.listdir(self.profiles))
        for name in ("Default", "default", "../Escape", "bad/name", "", "COM1", "x.xml"):
            with self.subTest(name=name), self.assertRaises(workshop.WorkshopError):
                w.create_profile(name)
        self.assertEqual(sorted(os.listdir(self.profiles)), before)

    def test_delete_removes_another_profile(self):
        w = workshop.Workshop(self.cd).load()
        self.assertEqual(w.delete_profile("Other"), "Other")
        self.assertFalse(os.path.exists(os.path.join(self.profiles, "Other.xml")))
        self.assertTrue(os.path.isfile(os.path.join(self.profiles, "Default.xml")))
        self.assertEqual(self.read_settings().current_profile, "Default")

    def test_delete_refuses_the_current_profile(self):
        w = workshop.Workshop(self.cd).load()
        with self.assertRaises(workshop.WorkshopError):
            w.delete_profile("Default")
        self.assertTrue(os.path.isfile(os.path.join(self.profiles, "Default.xml")))

    def test_delete_missing_and_unsafe_names_fail(self):
        w = workshop.Workshop(self.cd).load()
        for name in ("Nope", "../Default", ""):
            with self.subTest(name=name), self.assertRaises(workshop.WorkshopError):
                w.delete_profile(name)
        self.assertEqual(sorted(w.profile_names()), ["Default", "Other"])


class LibraryViewTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = self.dir.name
        self.cd = os.path.join(self.root, "compatdata", "123")
        self.workshop = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "7thWorkshop")
        self.mods = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "mods")
        os.makedirs(os.path.join(self.workshop, "profiles"))
        os.makedirs(self.mods)
        with open(os.path.join(self.workshop, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS)
        folder_mod(os.path.join(self.mods, "ModA"), "Mod A", "1.0", "id-a")
        make_iro(os.path.join(self.mods, "ModB.iro"), {"mod.xml": MOD_XML.replace("Example Mod", "Mod B")
                                                          .replace("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", "id-b").encode("utf-8")},
                 compress=True)
        folder_mod(os.path.join(self.mods, "ModD"), "Mod D", "3.0", "id-d")
        with open(os.path.join(self.workshop, "profiles", "Default.xml"), "w", encoding="utf-8") as f:
            f.write("""<?xml version="1.0" encoding="utf-8"?>
<Profile xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Items>
    <ProfileItem>
      <ModID>id-b</ModID><Settings /><Name>Mod B</Name><Category></Category><IsModActive>true</IsModActive>
    </ProfileItem>
    <ProfileItem>
      <ModID>id-a</ModID><Settings><ProfileSetting><ID>HighRes</ID><Value>1</Value></ProfileSetting></Settings>
      <Name>Mod A</Name><Category>Gameplay</Category><IsModActive>false</IsModActive>
    </ProfileItem>
    <ProfileItem>
      <ModID>id-c</ModID><Settings /><Name>Missing Mod</Name><Category></Category><IsModActive>true</IsModActive>
    </ProfileItem>
  </Items>
</Profile>""")
        with open(os.path.join(self.workshop, "library.xml"), "w", encoding="utf-8") as f:
            f.write("""<?xml version="1.0" encoding="utf-8"?>
<Library xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <DefaultUpdate>Notify</DefaultUpdate>
  <Items>
    <InstalledItem>
      <ModID>id-a</ModID>
      <CachedDetails>
        <ID>id-a</ID><Name>Mod A</Name><Author>A</Author>
        <LatestVersion><Version>1.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>1.0</Version></VersionDetails>
        <InstalledLocation>ModA</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
    <InstalledItem>
      <ModID>id-b</ModID>
      <CachedDetails>
        <ID>id-b</ID><Name>Mod B</Name><Author>B</Author>
        <LatestVersion><Version>2.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>2.0</Version></VersionDetails>
        <InstalledLocation>ModB.iro</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
    <InstalledItem>
      <ModID>id-d</ModID>
      <CachedDetails>
        <ID>id-d</ID><Name>Mod D</Name><Author>D</Author>
        <LatestVersion><Version>3.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>3.0</Version></VersionDetails>
        <InstalledLocation>ModD</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
  </Items>
  <PendingDelete />
</Library>""")

    def tearDown(self):
        self.dir.cleanup()

    def test_view_follows_profile_order_and_marks_missing(self):
        view = workshop.Workshop(self.cd).load().installed_view()
        self.assertTrue(view.settings_exists)
        self.assertTrue(view.profile_exists)
        self.assertEqual(view.profile_name, "Default")
        self.assertEqual([m.name for m in view.mods], ["Mod B", "Mod A", "Missing Mod", "Mod D"])
        self.assertEqual([m.active for m in view.mods], [True, False, True, False])
        self.assertEqual(view.mods[0].version, "2.0")
        self.assertEqual(view.mods[1].version, "1.0")
        self.assertTrue(view.mods[0].found)
        self.assertFalse(view.mods[2].found)
        self.assertEqual([m.name for m in view.active], ["Mod B"])
        self.assertEqual([m.name for m in view.disabled], ["Mod A", "Mod D"])
        self.assertEqual([m.name for m in view.missing], ["Missing Mod"])


class CatalogTest(unittest.TestCase):
    def test_catalog_fields(self):
        parsed = catalog.parse_bytes(CATALOG.encode("utf-8"), "https://example.com/c.xml")
        self.assertEqual(parsed.name, "Example Catalog")
        self.assertEqual(len(parsed.mods), 1)
        mod = parsed.mods[0]
        self.assertEqual(mod.name, "Example Mod")
        self.assertEqual(str(mod.latest.version), "1.2")
        self.assertEqual(mod.latest.download_size, 2048)
        self.assertEqual(mod.latest.size_bytes, 2048 * 1024)  # the catalog counts kilobytes
        self.assertEqual(mod.latest.preview_image, "https://example.com/preview.png")
        self.assertEqual(mod.tags, ["Gameplay", "Example"])
        self.assertEqual(mod.game_languages, ["EN, FR"])
        self.assertEqual(mod.latest.patches, ["iros://Url/https$example.com/mod.irop"])
        self.assertEqual(mod.patches[0].ver_from, "1.0,1.1")
        self.assertEqual(str(mod.patches[0].ver_to), "1.2")
        self.assertEqual(mod.requirements[0].mod_id, "bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66")

    def test_iros_links(self):
        self.assertEqual(catalog.http_url("iros://Url/https$example.com/a.iro"), "https://example.com/a.iro")
        self.assertEqual(catalog.http_url("iros://Url/https://example.com/a.iro"), "https://example.com/a.iro")
        self.assertEqual(catalog.http_url("https://example.com/a.iro"), "https://example.com/a.iro")
        self.assertEqual(catalog.http_url("iros://MegaSharedFolder/x"), "")
        self.assertEqual(catalog.http_links(["iros://Url/https$example.com/a.iro", "iros://ExternalUrl/"]),
                         ["https://example.com/a.iro", "https://example.com/a.iro"])
        self.assertEqual(catalog.iros_url("https://example.com/a.iro"), "iros://Url/https$example.com/a.iro")

    def test_gdrive_links_are_downloadable(self):
        self.assertEqual(catalog.gdrive_url("iros://GDrive/abc123_-"),
                         "https://docs.google.com/uc?id=abc123_-&export=download")
        self.assertEqual(catalog.gdrive_url("https://example.com/a.iro"), "")
        self.assertEqual(catalog.download_links([
            "iros://GDrive/abc123_-", "iros://Url/https$example.com/a.iro"]), [
            "https://docs.google.com/uc?id=abc123_-&export=download",
            "https://example.com/a.iro"])

    def test_merge_keeps_first_order_and_last_details(self):
        one = catalog.parse_bytes(CATALOG.encode("utf-8"))
        other = catalog.parse_bytes(CATALOG.replace("Example Mod", "Renamed Mod").encode("utf-8"))
        merged = catalog.merge([one, other])
        self.assertEqual(len(merged.mods), 1)
        self.assertEqual(merged.mods[0].name, "Renamed Mod")


class IroTest(unittest.TestCase):
    def test_plain_and_lzma_entries(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "plain.iro")
            make_iro(path, {"mod.xml": b"<ModInfo />", "a.bin": b"hello"})
            with iro.IroArchive(path) as arc:
                self.assertTrue(arc.valid())
                self.assertEqual(arc.names(), ["mod.xml", "a.bin"])
                self.assertEqual(arc.read("mod.xml"), b"<ModInfo />")
                self.assertEqual(arc.read("A.BIN"), b"hello")
            compressed = os.path.join(d, "compressed.iro")
            make_iro(compressed, {"mod.xml": b"<ModInfo><Name>x</Name></ModInfo>"}, compress=True)
            with iro.IroArchive(compressed) as arc:
                self.assertEqual(arc.read("mod.xml"), b"<ModInfo><Name>x</Name></ModInfo>")
            out = os.path.join(d, "out")
            with iro.IroArchive(path) as arc:
                self.assertEqual(arc.extract(out), 2)
            with open(os.path.join(out, "mod.xml"), "rb") as f:
                self.assertEqual(f.read(), b"<ModInfo />")

    def test_lzma_entry_without_the_encoders_last_bytes(self):
        # 7th Heaven's packer leaves off the bytes the decoder never needs; the loader reads such
        # entries, so the manager must too. A stream that is really cut short is still refused.
        import lzma
        data = bytes(random.Random(3).randrange(256) for _ in range(5000)) * 3
        filters = [{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}]
        body = lzma.compress(data, format=lzma.FORMAT_RAW, filters=filters)

        def decodes(length):
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
            return decoder.decompress(body[:length], max_length=len(data)) == data
        tight = body
        while decodes(len(tight) - 1):
            tight = tight[:-1]
        self.assertLess(len(tight), len(body))
        props = bytes([(2 * 5 + 0) * 9 + 3]) + struct.pack("<I", 1 << 16)
        header = struct.pack("<II", len(data), len(props)) + props
        self.assertEqual(iro._lzma(header + tight), data)
        with self.assertRaises(iro.IroError):
            iro._lzma(header + tight[:len(tight) // 2])

    def test_apply_patch_updates_adds_and_deletes(self):
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, "base.iro")
            patch = os.path.join(d, "patch.irop")
            make_iro(base, {"a.txt": b"old", "b.txt": b"remove me", "keep.txt": b"keep"})
            make_iro(patch, {
                "%IrosPatch:Deleted": "b.txt\n".encode("utf-16-le"),
                "a.txt": b"a much longer replacement",
                "new.txt": b"new file",
            })
            iro.apply_patch(base, patch)
            with iro.IroArchive(base) as archive:
                self.assertTrue(archive.valid())
                self.assertEqual(sorted(archive.names()), ["a.txt", "keep.txt", "new.txt"])
                self.assertEqual(archive.read("a.txt"), b"a much longer replacement")
                self.assertEqual(archive.read("keep.txt"), b"keep")
                self.assertEqual(archive.read("new.txt"), b"new file")

    def test_apply_patch_updates_in_place_when_it_fits(self):
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, "base.iro")
            patch = os.path.join(d, "patch.irop")
            make_iro(base, {"a.txt": b"old", "keep.txt": b"keep"})
            before = os.path.getsize(base)
            make_iro(patch, {"a.txt": b"new"})
            iro.apply_patch(base, patch)
            self.assertLessEqual(os.path.getsize(base), before + 4096)
            with iro.IroArchive(base) as archive:
                self.assertEqual(archive.read("a.txt"), b"new")
                self.assertEqual(archive.read("keep.txt"), b"keep")

    def test_lzs_entry(self):
        stream = bytes([0x07, ord("A"), ord("B"), ord("C"), 0xEE, 0xF0])
        self.assertEqual(iro._lzs(stream), b"ABCABC")

    def test_bad_signature(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.iro")
            with open(path, "wb") as f:
                f.write(b"nope" + b"\0" * 12)
            with self.assertRaises(iro.IroError):
                iro.IroArchive(path)


class PackageTest(unittest.TestCase):
    def test_folder_and_iro_and_zip(self):
        with tempfile.TemporaryDirectory() as d:
            folder = folder_mod(os.path.join(d, "folder"), version="1.2")
            info = package.read_mod_info(folder)
            self.assertEqual(info.mod.name, "Example Mod")
            self.assertEqual(str(info.mod.latest.version), "1.2")
            self.assertEqual(info.preview_file, "preview.png")
            self.assertEqual([o.id for o in info.config_options], ["HighRes", "BattleColor"])
            self.assertEqual(info.config_options[1].values[1].name, "Blue")
            self.assertEqual(info.mod.game_languages, ["EN", "FR"])
            self.assertEqual(info.order_before, ["bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66"])

            plain = os.path.join(d, "mod.iro")
            make_iro(plain, {"mod.xml": MOD_XML.encode("utf-8")})
            self.assertEqual(package.read_mod_info(plain).mod.name, "Example Mod")

            zipped = os.path.join(d, "mod.zip")
            with zipfile.ZipFile(zipped, "w") as z:
                z.writestr("mod.xml", MOD_XML)
            self.assertEqual(package.read_mod_info(zipped).mod.name, "Example Mod")

    def test_zip_with_iro(self):
        with tempfile.TemporaryDirectory() as d:
            inner = os.path.join(d, "inner.iro")
            make_iro(inner, {"mod.xml": MOD_XML.encode("utf-8")})
            zipped = os.path.join(d, "wrapped.zip")
            with zipfile.ZipFile(zipped, "w") as z:
                z.write(inner, "Example.iro")
            self.assertEqual(package.read_mod_info(zipped).mod.name, "Example Mod")

    @unittest.skipUnless(package.sevenzip(), "7z is not installed")
    def test_7z_package_and_nested_iro(self):
        with tempfile.TemporaryDirectory() as d:
            manifest = os.path.join(d, "mod.xml")
            with open(manifest, "w", encoding="utf-8") as f:
                f.write(MOD_XML)
            archive = os.path.join(d, "mod.7z")
            subprocess.run([package.sevenzip(), "a", "-bd", archive, manifest],
                           check=True, capture_output=True)
            self.assertEqual(package.read_mod_info(archive).mod.name, "Example Mod")
            inner = os.path.join(d, "inner.iro")
            make_iro(inner, {"mod.xml": MOD_XML.encode("utf-8")})
            wrapped = os.path.join(d, "wrapped.7z")
            subprocess.run([package.sevenzip(), "a", "-bd", wrapped, inner],
                           check=True, capture_output=True)
            self.assertEqual(package.read_mod_info(wrapped).mod.name, "Example Mod")

    def test_missing_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(package.PackageError):
                package.read_mod_xml(d)

    def test_extract_refuses_paths_outside_the_destination(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.iro")
            make_iro(path, {"../evil": b"x"})
            with iro.IroArchive(path) as arc:
                with self.assertRaises(iro.IroError):
                    arc.extract(os.path.join(d, "out"))


_MOD_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<ModInfo>
  <ID>{mod_id}</ID>
  <Name>{name}</Name>
  <Author>7thDroid</Author>
  <Version>1.0</Version>
  <Description>{name}.</Description>
  <Category>{category}</Category>
  <ConfigOption>
    <Name>Golden option</Name>
    <ID>GoldenOption</ID>
    <Type>Bool</Type>
    <Default>1</Default>
    <Option Value="0" Name="Off" />
    <Option Value="1" Name="On" />
  </ConfigOption>
  <ConfigOption>
    <Name>Battle color</Name>
    <ID>BattleColor</ID>
    <Type>List</Type>
    <Default>0</Default>
    <Option Value="0" Name="Original" />
    <Option Value="1" Name="Blue" />
  </ConfigOption>
  {constraints}
</ModInfo>
"""


def write_test_mod(folder, mod_id, name, category, before=None, after=None):
    constraint = ""
    if before or after:
        constraint = "<OrderConstraints>%s%s</OrderConstraints>" % (
            "".join("<Before>%s</Before>" % entry for entry in (before or [])),
            "".join("<After>%s</After>" % entry for entry in (after or [])))
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
        f.write(_MOD_TEMPLATE.format(mod_id=mod_id, name=name, category=category,
                                     constraints=constraint))
    return folder


LIBRARY = """<?xml version="1.0" encoding="utf-8"?>
<Library xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <DefaultUpdate>Notify</DefaultUpdate>
  <SomethingNew>kept</SomethingNew>
  <Items>
    <InstalledItem>
      <ModID>id-a</ModID>
      <ExtraItemField>keep</ExtraItemField>
      <CachedDetails>
        <ID>id-a</ID><Name>Mod A</Name><Author>A</Author>
        <LatestVersion><Version>1.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>1.0</Version></VersionDetails>
        <InstalledLocation>ModA</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
    <InstalledItem>
      <ModID>id-b</ModID>
      <ExtraItemField>keep b</ExtraItemField>
      <CachedDetails>
        <ID>id-b</ID><Name>Mod B</Name><Author>B</Author>
        <LatestVersion><Version>1.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>1.0</Version></VersionDetails>
        <InstalledLocation>ModB</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
    <InstalledItem>
      <ModID>id-d</ModID>
      <ExtraItemField>keep d</ExtraItemField>
      <CachedDetails>
        <ID>id-d</ID><Name>Mod D</Name><Author>D</Author>
        <LatestVersion><Version>1.0</Version></LatestVersion>
      </CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>1.0</Version></VersionDetails>
        <InstalledLocation>ModD</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>
  </Items>
  <PendingDelete>
    <string>old.tmp</string>
  </PendingDelete>
  <Tail>keep</Tail>
</Library>
"""

PROFILE = """<?xml version="1.0" encoding="utf-8"?>
<Profile xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Items>
    <ProfileItem>
      <ModID>id-a</ModID>
      <ExtraProfileItem>keep</ExtraProfileItem>
      <Settings>
        <ProfileSetting>
          <ID>GoldenOption</ID><Value>0</Value><ExtraSetting>keep</ExtraSetting>
        </ProfileSetting>
      </Settings>
      <Name>Mod A</Name><Category>Field Textures</Category><IsModActive>false</IsModActive>
    </ProfileItem>
    <ProfileItem>
      <ModID>id-b</ModID><Settings /><Name>Mod B</Name>
      <Category>Gameplay</Category><IsModActive>true</IsModActive>
    </ProfileItem>
    <ProfileItem>
      <ModID>id-c</ModID><Settings /><Name>Missing Mod</Name>
      <Category>Animations</Category><IsModActive>true</IsModActive>
    </ProfileItem>
  </Items>
  <OpenGLConfig>keep</OpenGLConfig>
  <SomethingNew>kept</SomethingNew>
</Profile>
"""


class InstalledEditsTest(unittest.TestCase):
    """Enable, disable, reorder, configure and remove installed mods in a real workshop."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "7thWorkshop")
        self.profiles = os.path.join(self.workshop_dir, "profiles")
        self.mods = os.path.join(self.cd, "pfx", "drive_c", "mods")
        os.makedirs(self.profiles)
        os.makedirs(self.mods)
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS.replace(r"C:\7thDroid\mods", r"C:\mods"))
        write_test_mod(os.path.join(self.mods, "ModA"), "id-a", "Mod A", "Field Textures",
                       before=["id-b"])
        write_test_mod(os.path.join(self.mods, "ModB"), "id-b", "Mod B", "Gameplay")
        write_test_mod(os.path.join(self.mods, "ModD"), "id-d", "Mod D", "Miscellaneous")
        with open(os.path.join(self.workshop_dir, "library.xml"), "w", encoding="utf-8") as f:
            f.write(LIBRARY)
        with open(os.path.join(self.profiles, "Default.xml"), "w", encoding="utf-8") as f:
            f.write(PROFILE)

    def tearDown(self):
        self.dir.cleanup()

    def shop(self):
        return workshop.Workshop(self.cd).load()

    def profile_text(self):
        with open(os.path.join(self.profiles, "Default.xml"), encoding="utf-8") as f:
            return f.read()

    def library_text(self):
        with open(os.path.join(self.workshop_dir, "library.xml"), encoding="utf-8") as f:
            return f.read()

    def order(self):
        return [item.mod_id for item in self.shop().load_profile().items]

    def test_enable_disable_updates_profile_and_keeps_unknown_elements(self):
        w = self.shop()
        self.assertEqual(w.set_mod_active("id-a", True), [])
        profile = w.load_profile()
        self.assertTrue(profile.get("id-a").active)
        text = self.profile_text()
        self.assertIn("<ExtraProfileItem>keep</ExtraProfileItem>", text)
        self.assertIn("<ExtraSetting>keep</ExtraSetting>", text)
        self.assertIn("<OpenGLConfig>keep</OpenGLConfig>", text)
        self.assertIn("<SomethingNew>kept</SomethingNew>", text)
        self.assertEqual({item.mod_id for item in profile.items}, {"id-a", "id-b", "id-c"})
        w.set_mod_active("Mod A", False)
        self.assertFalse(w.load_profile().get("id-a").active)
        # Unknown elements survive the second save too.
        self.assertIn("<ExtraSetting>keep</ExtraSetting>", self.profile_text())

    def test_game_language_and_control_presets(self):
        controls = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "Resources",
                                "Controls")
        os.makedirs(controls)
        for name in ("[Default] Steam.cfg", "1998.cfg", "notes.txt"):
            with open(os.path.join(controls, name), "w", encoding="utf-8") as f:
                f.write("x")
        w = self.shop()
        self.assertEqual(w.control_presets(), [("1998", "1998.cfg"),
                                               ("[Default] Steam", "[Default] Steam.cfg")])
        self.assertEqual(w.set_input_config("1998.cfg"), "1998.cfg")
        self.assertEqual(self.shop().settings.game_launch_settings["InGameConfigOption"],
                         "1998.cfg")
        with self.assertRaises(workshop.WorkshopError):
            w.set_input_config("missing.cfg")
        self.assertEqual(w.set_game_language("ff7_ja"), "ja")
        self.assertEqual(self.shop().game_language(), "ja")
        self.assertEqual(self.shop().settings.game_launch_settings["SelectedGameLanguage"],
                         "ja")
        # Switching to a language the active mods don't support deactivates them.
        removed = self.shop().deactivate_unsupported_language_mods()
        self.assertIn("Mod B", removed)
        self.assertIn("Missing Mod", removed)
        self.assertEqual(self.shop().load_profile().active_items, [])
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("id-b", True)

    def test_enable_installed_mod_missing_from_the_profile_adds_it_inactive_then_active(self):
        w = self.shop()
        self.assertNotIn("id-d", [item.mod_id for item in w.load_profile().items])
        w.set_mod_active("id-d", True)
        profile = w.load_profile()
        self.assertTrue(profile.get("id-d").active)
        self.assertEqual(profile.get("id-d").name, "Mod D")
        self.assertEqual(profile.get("id-d").category, "Miscellaneous")
        self.assertEqual(set(self.order()), {"id-a", "id-b", "id-c", "id-d"})

    def test_enable_missing_mod_fails_without_changing_the_profile(self):
        before = self.profile_text()
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("id-c", True)
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("No Such Mod", True)
        self.assertEqual(self.profile_text(), before)

    def test_move_up_and_down(self):
        w = self.shop()
        self.assertEqual(w.move_mod("id-b", 1), 3)
        self.assertEqual(self.order(), ["id-a", "id-c", "id-b"])
        self.assertEqual(w.move_mod("id-b", -1), 2)
        self.assertEqual(self.order(), ["id-a", "id-b", "id-c"])
        self.assertIn("<ExtraProfileItem>keep</ExtraProfileItem>", self.profile_text())

    def test_read_preview_from_the_mod_folder(self):
        def set_preview(folder, name):
            path = os.path.join(self.mods, folder, "mod.xml")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("</ModInfo>", "<PreviewFile>%s</PreviewFile></ModInfo>" % name))

        set_preview("ModB", r"images\preview.png")
        os.makedirs(os.path.join(self.mods, "ModB", "images"))
        with open(os.path.join(self.mods, "ModB", "images", "preview.png"), "wb") as f:
            f.write(b"picture")
        set_preview("ModD", "../ModB/images/preview.png")
        self.assertEqual(self.shop().read_preview("id-b"), b"picture")
        self.assertIsNone(self.shop().read_preview("id-a"))  # no PreviewFile
        self.assertIsNone(self.shop().read_preview("id-d"))  # outside its own folder

    def test_move_active_skips_inactive_mods(self):
        w = self.shop()
        self.assertEqual(w.active_rank("id-b"), 1)
        self.assertIsNone(w.active_rank("id-a"))
        # C passes B, the only active mod before it; the inactive A doesn't count.
        self.assertEqual(w.move_active("id-c", -1), 1)
        self.assertEqual(self.order(), ["id-a", "id-c", "id-b"])
        before = self.profile_text()
        with self.assertRaises(workshop.WorkshopError):
            w.move_active("id-c", -1)  # the top of the load order
        with self.assertRaises(workshop.WorkshopError):
            w.move_active("id-b", 1)  # the bottom
        with self.assertRaises(workshop.WorkshopError):
            w.move_active("id-a", 1)  # not active
        self.assertEqual(self.profile_text(), before)
        self.assertEqual(w.move_active("id-c", 1), 2)
        self.assertEqual(self.order(), ["id-a", "id-b", "id-c"])

    def test_move_refuses_to_break_order_constraints(self):
        before = self.profile_text()
        w = self.shop()
        # Mod A must load before Mod B, so neither can cross the other.
        with self.assertRaises(workshop.OrderConstraintError):
            w.move_mod("id-a", 1)
        with self.assertRaises(workshop.OrderConstraintError):
            w.move_mod("id-b", -1)
        self.assertEqual(self.profile_text(), before)
        # Mod C has no constraint: it can move between the two.
        self.assertEqual(w.move_mod("id-c", -1), 2)
        self.assertEqual(self.order(), ["id-a", "id-c", "id-b"])
        self.assertEqual(w.move_mod("id-c", -1), 1)
        self.assertEqual(self.order(), ["id-c", "id-a", "id-b"])

    def test_move_at_the_edges_changes_nothing(self):
        w = self.shop()
        with self.assertRaises(workshop.WorkshopError):
            w.move_mod("id-a", -1)
        with self.assertRaises(workshop.WorkshopError):
            w.move_mod("id-c", 1)
        self.assertEqual(self.order(), ["id-a", "id-b", "id-c"])

    def test_configure_writes_profile_settings_and_validates(self):
        w = self.shop()
        options = {option.option.id: option.value for option in w.mod_options("id-a")}
        self.assertEqual(options, {"GoldenOption": 0, "BattleColor": 0})
        w.set_mod_settings("id-a", {"GoldenOption": 1, "BattleColor": 1})
        settings = {setting.id: setting.value
                    for setting in w.load_profile().get("id-a").settings}
        self.assertEqual(settings, {"GoldenOption": 1, "BattleColor": 1})
        self.assertIn("<ExtraSetting>keep</ExtraSetting>", self.profile_text())
        for bad in ({"GoldenOption": 2}, {"BattleColor": 9}, {"Nope": 1}):
            with self.subTest(bad=bad), self.assertRaises(workshop.WorkshopError):
                w.set_mod_settings("id-a", bad)
        self.assertEqual({setting.id: setting.value
                          for setting in w.load_profile().get("id-a").settings},
                         {"GoldenOption": 1, "BattleColor": 1})
        with self.assertRaises(workshop.WorkshopError):
            w.set_mod_settings("id-d", {"GoldenOption": 1})

    def test_duplicate_option_ids_collapse_to_one_profile_setting(self):
        path = os.path.join(self.profiles, "Default.xml")
        # Simulate section headers that reuse an ID: two entries with the same ID.
        text = self.profile_text().replace(
            "<Settings /><Name>Mod B</Name>",
            "<Settings><ProfileSetting><ID>Menu Options</ID><Value>0</Value></ProfileSetting>"
            "<ProfileSetting><ID>Menu Options</ID><Value>0</Value></ProfileSetting></Settings>"
            "<Name>Mod B</Name>")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        w = self.shop()
        w.set_mod_settings("id-b", {"GoldenOption": 1, "BattleColor": 1})
        settings = [(s.id, s.value) for s in w.load_profile().get("id-b").settings]
        self.assertEqual(settings, [("GoldenOption", 1), ("BattleColor", 1)])

    def test_auto_sort_uses_category_order_and_constraints(self):
        w = self.shop()
        w.set_mod_active("id-d", True)
        self.assertEqual(w.auto_sort(), ["id-d", "id-c", "id-a", "id-b"])
        self.assertEqual(self.order(), ["id-d", "id-c", "id-a", "id-b"])
        self.assertIn("<ExtraProfileItem>keep</ExtraProfileItem>", self.profile_text())

    def test_readme_and_code_files(self):
        readme = os.path.join(self.mods, "ModA", "readme.txt")
        with open(readme, "w", encoding="utf-8") as f:
            f.write("Mod A readme\nsecond line")
        manifest = os.path.join(self.mods, "ModA", "mod.xml")
        with open(manifest, encoding="utf-8") as f:
            text = f.read()
        with open(manifest, "w", encoding="utf-8") as f:
            f.write(text.replace("</ModInfo>",
                                 "<LoadLibrary>lib/example.dll</LoadLibrary></ModInfo>"))
        w = self.shop()
        self.assertEqual(w.read_readme("id-a"), ("readme.txt", "Mod A readme\nsecond line"))
        self.assertIsNone(w.read_readme("id-b"))
        self.assertEqual(w.mod_code_files("id-a"), ["lib/example.dll"])

    def test_update_type_is_written_and_read_back(self):
        w = self.shop()
        self.assertEqual(w.set_update_type("id-a", "Install"), "Install")
        self.assertEqual(self.shop().update_type("id-a"), "Install")
        self.assertIn("<UpdateType>Install</UpdateType>", self.library_text())
        with self.assertRaises(workshop.WorkshopError):
            w.set_update_type("id-a", "Something")

    def test_remove_deletes_the_mod_and_keeps_unknown_library_elements(self):
        w = self.shop()
        result = w.remove_mod("Mod A")
        self.assertEqual(result.profile_removed, 1)
        self.assertEqual(result.files_deleted, ["old.tmp", "ModA"])
        self.assertFalse(os.path.exists(os.path.join(self.mods, "ModA")))
        self.assertFalse(w.load_profile().get("id-a"))
        self.assertIsNone(w.load_library().get("id-a"))
        text = self.library_text()
        self.assertIn("<SomethingNew>kept</SomethingNew>", text)
        self.assertIn("<Tail>keep</Tail>", text)
        self.assertIn("<ExtraItemField>keep b</ExtraItemField>", text)
        self.assertNotIn("Mod A", text)
        self.assertEqual([mod.id for mod in self.shop().installed_view().missing], ["id-c"])
        self.assertEqual([mod.id for mod in self.shop().installed_view().mods],
                         ["id-b", "id-c", "id-d"])

    def test_remove_locked_files_stay_in_pending_delete_and_are_retried(self):
        from unittest import mock
        w = self.shop()
        with mock.patch("manager.library.remove_path", side_effect=OSError("in use")):
            result = w.remove_mod("id-b")
        self.assertEqual(result.pending_delete, ["ModB"])
        self.assertTrue(os.path.isdir(os.path.join(self.mods, "ModB")))
        self.assertIsNone(w.load_library().get("id-b"))
        self.assertIn("<string>ModB</string>", self.library_text())
        library_file = library.LibraryFile.load(os.path.join(self.workshop_dir, "library.xml"))
        again = library_file.attempt_deletions(self.mods)
        self.assertEqual(again.deleted, ["ModB"])
        self.assertEqual(again.pending, [])
        library_file.save()
        self.assertFalse(os.path.exists(os.path.join(self.mods, "ModB")))
        self.assertNotIn("<string>ModB</string>", self.library_text())

    def test_remove_missing_mod_only_removes_the_profile_item(self):
        before = self.library_text()
        w = self.shop()
        result = w.remove_mod("id-c")
        self.assertEqual(result.profile_removed, 1)
        self.assertEqual(result.files_deleted, [])
        self.assertFalse(w.load_profile().get("id-c"))
        self.assertEqual(self.library_text(), before)

    def test_remove_refuses_paths_outside_the_library(self):
        escape = os.path.join(self.cd, "pfx", "drive_c", "escape")
        os.makedirs(escape)
        with open(os.path.join(self.workshop_dir, "library.xml"), "r+", encoding="utf-8") as f:
            text = f.read().replace("ModD", "../escape")
            f.seek(0)
            f.write(text)
            f.truncate()
        before = self.profile_text()
        w = self.shop()
        with self.assertRaises(workshop.WorkshopError):
            w.remove_mod("id-d")
        self.assertTrue(os.path.isdir(escape))
        self.assertIsNotNone(w.load_library().get("id-d"))
        self.assertEqual(self.profile_text(), before)

    def test_library_put_updates_details_and_keeps_unknown_elements(self):
        path = os.path.join(self.workshop_dir, "library.xml")
        library_file = library.LibraryFile.load(path)
        installed = library_file.get("id-a")
        installed.mod.name = "Mod A Renamed"
        installed.versions[0].details.version = number("2.0")
        installed.versions[0].version = number("2.0")
        installed.versions[0].location = "ModA2"
        library_file.put(installed)
        library_file.save()
        again = workshop.parse_library(path)
        self.assertEqual(again.get("id-a").mod.name, "Mod A Renamed")
        self.assertEqual(str(again.get("id-a").version), "2.0")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("<ExtraItemField>keep</ExtraItemField>", text)
        self.assertIn("<SomethingNew>kept</SomethingNew>", text)

    def test_view_marks_profile_items_and_offers_options(self):
        view = self.shop().installed_view()
        by_id = {mod.id: mod for mod in view.mods}
        self.assertTrue(by_id["id-a"].in_profile)
        self.assertEqual(by_id["id-a"].options[0].id, "GoldenOption")
        self.assertEqual(by_id["id-a"].settings[0].value, 0)
        self.assertFalse(by_id["id-d"].in_profile)
        self.assertTrue(by_id["id-c"].in_profile)
        self.assertFalse(by_id["id-c"].found)

    def test_pending_delete_dedupes_case_insensitively(self):
        path = os.path.join(self.workshop_dir, "library.xml")
        library_file = library.LibraryFile.load(path)
        self.assertEqual(library_file.queue_pending_delete(["ModB", "modb"]), ["ModB"])
        pending = library_file.root.find("PendingDelete")
        self.assertEqual([entry.text for entry in pending.findall("string")],
                         ["old.tmp", "ModB"])


_DEP_MOD = """<?xml version="1.0" encoding="utf-8"?>
<ModInfo>
  <ID>{mod_id}</ID><Name>{name}</Name><Author>7thDroid</Author><Version>{version}</Version>
  <Category>Gameplay</Category>
  {languages}
  {compatibility}
</ModInfo>
"""


class DependencyParityTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "7thWorkshop")
        self.mods = os.path.join(self.cd, "pfx", "drive_c", "mods")
        self.profiles = os.path.join(self.workshop_dir, "profiles")
        os.makedirs(self.profiles)
        os.makedirs(self.mods)
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS.replace(r"C:\7thDroid\mods", r"C:\mods"))
        self.library = library.LibraryFile.create(os.path.join(self.workshop_dir, "library.xml"))
        self.add("base", "Base", compatibility="")
        self.add("needs", "Needs", compatibility=(
            '<Compatibility><Require ModID="base" Versions="1.0">Base</Require></Compatibility>'))
        self.add("needs-v2", "Needs V2", compatibility=(
            '<Compatibility><Require ModID="base" Versions="2.0">Base</Require></Compatibility>'))
        self.add("missing", "Missing Need", compatibility=(
            '<Compatibility><Require ModID="not-installed">Another mod</Require></Compatibility>'))
        self.add("conflict", "Conflict", compatibility=(
            '<Compatibility><Forbid ModID="base" Versions="1.0">Base</Forbid></Compatibility>'))
        self.add("blocker", "Blocker", compatibility=(
            '<Compatibility><Forbid ModID="needs">Needs</Forbid></Compatibility>'))
        self.library.save()
        workshop.write_profile(Profile(name="Default"),
                               os.path.join(self.profiles, "Default.xml"))

    def tearDown(self):
        self.dir.cleanup()

    def add(self, key, name, compatibility="", languages=""):
        folder = os.path.join(self.mods, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(_DEP_MOD.format(mod_id=key, name=name, version="1.0",
                                    compatibility=compatibility, languages=languages))
        info = package.read_mod_info(folder)
        self.library.put(InstalledItem(
            mod_id=key, mod=info.mod,
            versions=[InstalledVersion(details=info.mod.latest, location=name)]))

    def shop(self):
        return workshop.Workshop(self.cd).load()

    def active(self, shop=None):
        shop = shop or self.shop()
        return {item.mod_id for item in shop.load_profile().active_items}

    def test_requires_pull_in_installed_mods(self):
        warnings = self.shop().set_mod_active("needs", True)
        self.assertEqual(self.active(), {"needs", "base"})
        self.assertIn("Enabled required mod Base.", warnings)

    def test_forbid_deactivates_an_active_mod(self):
        shop = self.shop()
        shop.set_mod_active("base", True)
        self.assertEqual(self.active(), {"base"})
        warnings = self.shop().set_mod_active("conflict", True)
        self.assertEqual(self.active(), {"conflict"})
        self.assertIn("Disabled Base because it conflicts.", warnings)

    def test_active_mod_forbidding_the_new_mod_blocks_activation(self):
        shop = self.shop()
        shop.set_mod_active("blocker", True)
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("needs", True)
        self.assertEqual(self.active(), {"blocker"})

    def test_required_version_mismatch_warns_but_activates(self):
        warnings = self.shop().set_mod_active("needs-v2", True)
        self.assertIn("Needs Base version 2.0; 1.0 is installed.", " ".join(warnings))
        self.assertIn("needs-v2", self.active())
        self.assertNotIn("base", self.active())

    def test_mods_without_languages_are_english_only(self):
        self.add("english-only", "English Only", languages="")
        self.add("french", "French", languages="<GameLanguage>FR</GameLanguage>")
        self.library.save()
        settings = os.path.join(self.workshop_dir, "settings.xml")
        with open(settings, encoding="utf-8") as f:
            text = f.read()
        with open(settings, "w", encoding="utf-8") as f:
            f.write(text.replace("<SelectedGameLanguage>en</SelectedGameLanguage>",
                                 "<SelectedGameLanguage>fr</SelectedGameLanguage>"))
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("english-only", True)
        self.shop().set_mod_active("french", True)
        self.assertIn("french", self.active())

    def test_missing_requirement_warns_but_activates(self):
        warnings = self.shop().set_mod_active("missing", True)
        self.assertIn("Needs Another mod, which is not installed.", warnings)
        self.assertIn("missing", self.active())

    # ---- the launch check -------------------------------------------------------------------


    def activate(self, *mod_ids):
        """Switch mods on in the profile directly, without the checks set_mod_active makes."""
        shop = self.shop()
        profile_file = shop.profile_file()
        for mod_id in mod_ids:
            if profile_file.has(mod_id):
                profile_file.set_active(mod_id, True)
            else:
                name = shop.load_library().get(mod_id).mod.name
                profile_file.add(ProfileItem(mod_id=mod_id, name=name, active=True))
        profile_file.save()

    def test_nothing_wrong_when_requirements_are_active(self):
        self.activate("base", "needs")
        self.assertEqual(self.shop().launch_problems(), [])

    def test_a_requirement_that_is_not_installed(self):
        self.activate("missing")
        self.assertEqual(self.shop().launch_problems(),
                         ["Missing Need needs Another mod, which is not installed."])
        entry = self.shop().launch_problem_entries()[0]
        self.assertEqual((entry["kind"], entry["mod_id"], entry["other_id"]),
                         ("missing", "missing", "not-installed"))

    def test_a_requirement_installed_but_not_active(self):
        self.activate("needs")
        self.assertEqual(self.shop().launch_problems(),
                         ["Needs needs Base, which is installed but not active in this profile."])

    def test_a_version_out_of_range(self):
        self.activate("needs-v2", "base")
        self.assertEqual(self.shop().launch_problems(),
                         ["Needs V2 needs Base version 2.0; 1.0 is installed."])

    def test_an_active_mod_forbidden_by_another(self):
        self.activate("base", "conflict")
        problems = self.shop().launch_problem_entries()
        self.assertEqual([(p["kind"], p["mod_id"], p["other_id"]) for p in problems],
                         [("conflict", "conflict", "base")])
        self.assertIn("conflicts with", problems[0]["text"])

    def test_a_forbidden_mod_that_is_not_active_is_fine(self):
        self.activate("conflict")
        self.assertEqual(self.shop().launch_problems(), [])

    def test_inactive_mods_are_ignored(self):
        self.activate("base")
        self.assertEqual(self.shop().launch_problems(), [])  # needs, missing and conflict are off

    def test_catalog_requirements_count_too(self):
        record = self.shop().load_library().get("base")
        record.mod.requirements = [Requirement(mod_id="elsewhere", description="Elsewhere")]
        self.library.put(record)
        self.library.save()
        self.activate("base")
        self.assertEqual(self.shop().launch_problems(),
                         ["Base needs Elsewhere, which is not installed."])

    def test_ignoring_compatibility_skips_versions_and_conflicts_only(self):
        settings = os.path.join(self.workshop_dir, "settings.xml")
        with open(settings, encoding="utf-8") as f:
            text = f.read()
        with open(settings, "w", encoding="utf-8") as f:
            f.write(text.replace("<GeneralOptions>AutoSortMods</GeneralOptions>",
                                 "<GeneralOptions>BypassCompatibility</GeneralOptions>"))
        self.activate("base", "conflict", "needs-v2", "missing")
        self.assertEqual(self.shop().launch_problems(),
                         ["Missing Need needs Another mod, which is not installed."])


if __name__ == "__main__":
    unittest.main()

