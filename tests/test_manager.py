"""Tests for lib/manager: 7th Heaven's settings, profiles, library, catalogs and packages.

    python3 -m unittest discover -s tests
"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import catalog, iro, package, paths, workshop  # noqa: E402
from manager.model import Profile, ProfileItem, ProfileSetting  # noqa: E402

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
  <LibraryLocation>C:\\7th Heaven\\mods</LibraryLocation>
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
        self.assertEqual(s.library_location, r"C:\7th Heaven\mods")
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
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7th Heaven", "7thWorkshop")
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
        self.workshop = os.path.join(self.cd, "pfx", "drive_c", "7th Heaven", "7thWorkshop")
        self.mods = os.path.join(self.cd, "pfx", "drive_c", "7th Heaven", "mods")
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


if __name__ == "__main__":
    unittest.main()
