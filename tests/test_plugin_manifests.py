"""Verify Muse-BugHunter plugin & MCP manifests point to real in-repo servers."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PLUGIN_ROOT_PREFIX = {
    ".muse-plugin/plugin.json": "${MUSE_PLUGIN_ROOT}/",
    "mcp_config.json": "${PLUGIN_ROOT}/",
}


def servers(manifest):
    config = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
    return config["mcpServers"]


class PluginManifestTest(unittest.TestCase):
    def test_every_manifest_starts_both_servers_from_plugin_root(self):
        expected = {
            "hackerone": "mcp/hackerone/server.py",
            "muse-bughunter": "mcp/muse_bughunter/server.py",
        }
        for manifest, prefix in PLUGIN_ROOT_PREFIX.items():
            srv_map = servers(manifest)
            for name, rel_target in expected.items():
                with self.subTest(manifest=manifest, server=name):
                    self.assertIn(name, srv_map)
                    srv = srv_map[name]
                    self.assertEqual(srv["command"], "python3")
                    self.assertGreaterEqual(len(srv["args"]), 1)
                    script = srv["args"][0]
                    self.assertTrue(script.startswith(prefix), script)
                    relative = script[len(prefix):]
                    self.assertEqual(relative, rel_target)
                    self.assertTrue((ROOT / relative).is_file())

    def test_mcp_config_carries_no_hardcoded_credentials(self):
        for name, srv in servers("mcp_config.json").items():
            with self.subTest(server=name):
                self.assertNotIn("env", srv)


if __name__ == "__main__":
    unittest.main()
