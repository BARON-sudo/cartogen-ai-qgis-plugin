"""R03 of the 1.20.0 merged findings register (code audit N2), fixed for 1.20.1: the WorldPop raster must survive the lookup cache's expiry.

The 30-minute lookup cache deleted the local_path of every expired entry. For WorldPop that path is the raster the layer reads, including the
whole-country file kept in <project>/data/00_raw/worldpop, so the first lookup after expiry deleted a layer's data. These tests fail on 1.20.0,
where the simulated expiry removed the file. Waiting the real 30 minutes in QGIS is left to the hand test; the eviction itself is what this checks."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from cartogen_ai.core.agent.tools import _cache_utils
from cartogen_ai.core.agent.tools import humanitarian_tools as ht
from tests.test_humanitarian_tools_worldpop import _YEM_LISTING, _mock_response, _mock_safe_opener


def _expire(cache):
    """Move every entry of `cache` past its TTL, as if 30 minutes had gone by."""
    for key, (stamp, value) in list(cache._store.items()):
        cache._store[key] = (stamp - cache._ttl - 1, value)


class TestEvictionKeepsFilesALayerReads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cg_r03_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = _cache_utils.TTLCache(ttl_seconds=1800, on_evict=ht._cleanup_cached_local_path)

    def _file(self, folder, name):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "wb") as fh:
            fh.write(b"II*\x00raster")
        return path

    def test_an_expired_worldpop_clip_is_not_deleted(self):
        clip = self._file(self.tmp, "clip.tif")
        self.cache.set("wp", {"success": True, "local_path": clip, "layer_reads_local_path": True})
        _expire(self.cache)
        self.assertIsNone(self.cache.get("wp"))
        self.assertTrue(os.path.exists(clip), "the raster a layer reads was deleted on cache expiry")

    def test_a_whole_country_file_outside_the_temp_folder_is_never_deleted(self):
        # Even without the flag (an older cached entry), a cache only ever cleans up inside the system temporary folder.
        project = tempfile.mkdtemp(prefix="cg_r03_project_", dir=os.path.expanduser("~"))
        self.addCleanup(shutil.rmtree, project, True)
        country = self._file(os.path.join(project, "data", "00_raw", "worldpop"), "yem_ppp_2020.tif")
        self.cache.set("wp", {"success": True, "local_path": country})
        _expire(self.cache)
        self.cache.get("wp")
        self.assertTrue(os.path.exists(country))

    def test_a_replaced_entry_keeps_its_raster_too(self):
        clip = self._file(self.tmp, "clip.tif")
        self.cache.set("wp", {"local_path": clip, "layer_reads_local_path": True})
        self.cache.set("wp", {"local_path": self._file(self.tmp, "clip2.tif"), "layer_reads_local_path": True})
        self.assertTrue(os.path.exists(clip))

    def test_other_expired_temp_downloads_are_still_cleaned_up(self):
        # SEC-004 keeps working for entries no layer reads (the boundary downloads: their layers read a kept copy).
        fd, path = tempfile.mkstemp(suffix=".geojson")
        os.close(fd)
        self.cache.set("gb", {"local_path": path})
        _expire(self.cache)
        self.cache.get("gb")
        self.assertFalse(os.path.exists(path))


class TestWorldpopResultsAreMarked(unittest.TestCase):
    def setUp(self):
        ht._LOOKUP_CACHE._store.clear()
        self.addCleanup(ht._LOOKUP_CACHE._store.clear)

    @mock.patch.object(ht, "_is_safe_url", return_value=None)          # no DNS lookup in the offline test
    @mock.patch.object(ht, "_build_safe_opener")
    @mock.patch("urllib.request.urlopen")
    def test_a_whole_country_download_without_cache_folder_survives_expiry(self, urlopen, opener, _safe):
        urlopen.return_value = _mock_response(_YEM_LISTING)
        opener.return_value = _mock_safe_opener(_mock_response(b"fake-tiff-bytes"))
        res = ht.fetch_worldpop_population_network_phase("YEM", allow_whole_country=True)
        self.assertTrue(res.get("success"), res)
        self.addCleanup(lambda: os.path.exists(res["local_path"]) and os.remove(res["local_path"]))
        self.assertTrue(res["layer_reads_local_path"])
        _expire(ht._LOOKUP_CACHE)
        for key in list(ht._LOOKUP_CACHE._store):
            ht._LOOKUP_CACHE.get(key)
        self.assertTrue(os.path.exists(res["local_path"]))

    @mock.patch.object(ht, "_is_safe_url", return_value=None)
    @mock.patch.object(ht, "_download_to_file")
    @mock.patch("urllib.request.urlopen")
    def test_the_kept_country_file_survives_expiry(self, urlopen, download, _safe):
        urlopen.return_value = _mock_response(_YEM_LISTING)
        cache_dir = tempfile.mkdtemp(prefix="cg_r03_wp_", dir=os.path.expanduser("~"))
        self.addCleanup(shutil.rmtree, cache_dir, True)

        def _write(url, path):
            with open(path, "wb") as fh:
                fh.write(b"II*\x00country")
        download.side_effect = _write
        res = ht.fetch_worldpop_population_network_phase("YEM", allow_whole_country=True, cache_dir=cache_dir)
        self.assertTrue(res.get("success"), res)
        self.assertTrue(res["layer_reads_local_path"])
        _expire(ht._LOOKUP_CACHE)
        for key in list(ht._LOOKUP_CACHE._store):
            ht._LOOKUP_CACHE.get(key)
        self.assertTrue(os.path.exists(res["country_file"]))


class TestInsideTempFolder(unittest.TestCase):
    def test_the_rule(self):
        root = tempfile.mkdtemp(prefix="cg_r03_root_")
        self.addCleanup(shutil.rmtree, root, True)
        self.assertTrue(ht._inside_temp_folder(os.path.join(root, "a.tif"), temp_dir=os.path.dirname(root)))
        self.assertFalse(ht._inside_temp_folder(os.path.join(os.path.expanduser("~"), "a.tif"), temp_dir=root))
        self.assertFalse(ht._inside_temp_folder(root + "_sibling/a.tif", temp_dir=root))


if __name__ == "__main__":
    unittest.main()
