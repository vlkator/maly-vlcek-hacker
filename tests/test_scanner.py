"""python3 -m unittest discover tests"""
import http.server
import ipaddress
import json
import socket
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/maly-vlcek-hacker/scripts"))
import scanner as sc  # noqa: E402
import vlcek_hacker as wb  # noqa: E402

DESC = """<root><service><serviceType>urn:schemas-upnp-org:service:Other:1</serviceType><controlURL>/no</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>/ctl</controlURL></service></root>"""


class FakeRouter(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def send(self, code, body, **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        self.send(200, DESC)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.seen.append((self.path, self.headers["SOAPAction"]))
        if "<NewPortMappingIndex>0<" in body:
            self.send(200, "<NewProtocol>TCP</NewProtocol><NewExternalPort>8443</NewExternalPort><NewInternalClient>192.168.1.9</NewInternalClient>")
        else:
            self.send(500, "<errorCode>713</errorCode>")


def bare(gateway="127.0.0.1"):
    s = sc.Scanner.__new__(sc.Scanner)
    s.gateway, s.ip, s.wifi = gateway, "127.0.0.1", (None, None)
    s.subnet = ipaddress.ip_network("127.0.0.0/24")
    s.plan, s.results = {c["id"]: c for c in sc.router_plan()}, {}
    s._igd, s._igd_done, s._lock = None, False, threading.Lock()
    return s


class Safety(unittest.TestCase):
    def test_only_private_direct_networks(self):
        self.assertEqual(str(sc.make_subnet("192.168.1.5", "192.168.1.1", 24)), "192.168.1.0/24")
        self.assertEqual(sc.make_subnet("10.0.3.5", "10.0.0.1", 16).num_addresses, 256)
        self.assertEqual(sc.make_subnet("192.168.1.5", "192.168.1.1", 28).num_addresses, 16)
        for bad in [("8.8.8.9", "8.8.8.8", 24), ("192.168.1.5", "192.168.2.1", 24), ("100.64.0.2", "100.64.0.1", 24)]:
            with self.assertRaises(sc.NetError):
                sc.make_subnet(*bad)

    def test_unplanned_target_refused(self):
        with self.assertRaises(KeyError):
            bare().shoot("dev-8.8.8.8")

    def test_consent_required(self):
        g = wb.Game(True)
        g.call("hello", {})
        for action in ("shoot", "discover", "report"):
            with self.assertRaises(wb.NoConsent):
                g.call(action, {"id": "wifi"})
        with self.assertRaises(wb.NoConsent):
            g.call("start", {"own": False})

    def test_levels_are_complete(self):
        ports = [c for checks in sc.LEVELS.values() for c in checks if isinstance(c, int)]
        self.assertEqual(sorted(ports), sorted(sc.ROUTER_PORTS))  # each port once, none forgotten
        self.assertEqual([len(checks) for checks in sc.LEVELS.values()], [sc.MAX_SHOTS] * 3)
        basic = {c["id"] for c in sc.router_plan(sc.BASIC_SHOTS)}
        self.assertLessEqual({"wifi", "admin", "upnp", "forwards", "port-79", "port-22", "port-8291"}, basic)
        levels = [c["level"] for c in sc.router_plan()]
        self.assertEqual(levels, sorted(levels))
        self.assertEqual(set(levels), {1, 2, 3})

    def test_hostile_names(self):
        self.assertEqual(sc.clean("a\n<script>\x1b`x`"), "a script x")

    def test_upnp_stays_on_gateway(self):
        with mock.patch.object(sc, "http_request") as http:
            self.assertIsNone(bare()._mappings("http://203.0.113.5/x.xml"))
            http.assert_not_called()


class Parsers(unittest.TestCase):
    def test_gateway(self):
        self.assertEqual(sc.parse_proc_route("Iface D G F\nwlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\n"), "192.168.1.1")
        self.assertEqual(sc.parse_windows_route("  0.0.0.0  0.0.0.0  10.0.0.1  10.0.0.7  55\n  0.0.0.0  0.0.0.0  192.168.0.1  192.168.0.7  35\n"), "192.168.0.1")

    def test_prefix(self):
        self.assertEqual(sc.parse_prefix("2: wlan0 inet 192.168.1.5/25 brd", "192.168.1.5"), 25)
        self.assertEqual(sc.parse_prefix("inet 192.168.1.5 netmask 0xffffff00 broadcast", "192.168.1.5"), 24)
        self.assertEqual(sc.parse_prefix("Adresa IPv4: 192.168.1.5\r\n Maska podsítě: 255.255.254.0", "192.168.1.5"), 23)
        self.assertIsNone(sc.parse_prefix("192.168.1.55/24", "192.168.1.5"))

    def test_arp(self):
        net = ipaddress.ip_network("192.168.1.0/24")
        text = """? (192.168.1.7) at a4:5:6:7:8:9 on en0 ifscope [ethernet]
  192.168.1.8           a4-05-06-07-08-0a     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
192.168.1.9 0x1 0x0 00:00:00:00:00:00 * wlan0
? (192.168.1.10) at (incomplete) on en0"""
        self.assertEqual(sc.parse_arp(text, net), {"192.168.1.7": "a4:05:06:07:08:09", "192.168.1.8": "a4:05:06:07:08:0a"})

    def test_wifi_kinds(self):
        for raw, kind in {"WPA2": "wpa2", "WPA1 WPA2": "wpa1", "WPA2 WPA3": "wpa3", "open": "open", "WEP": "wep",
                          "WPA2-Personal": "wpa2", "WPA2-Personal tkip": "wpa1", "WPA-Personal": "wpa1", "WPA3-Personal": "wpa3",
                          "spairport_security_mode_wpa2_personal": "wpa2", "spairport_security_mode_wpa2_personal_mixed": "wpa1",
                          "spairport_security_mode_wpa3_transition": "wpa3", "spairport_security_mode_none": "open", "???": None}.items():
            self.assertEqual(sc.classify_wifi(raw), kind, raw)

    def test_wifi_sources(self):
        self.assertEqual(sc.parse_nmcli("no:WPA2:Soused\nyes:WPA2:Do\\:ma\n"), ("Do:ma", "WPA2"))
        self.assertEqual(sc.parse_nmcli("yes::Kavarna\n"), ("Kavarna", "open"))
        cz = "    SSID                   : Doma\n    BSSID                  : aa:bb\n    Ověřování              : WPA2-Personal\n    Šifra                  : CCMP\n"
        self.assertEqual(sc.parse_netsh(cz), ("Doma", "WPA2-Personal"))
        self.assertEqual(sc.parse_netsh("není připojeno"), (None, None))
        mac = {"SPAirPortDataType": [{"spairport_airport_interfaces": [{"spairport_current_network_information": {
            "_name": "Doma", "spairport_security_mode": "spairport_security_mode_wpa3_personal"}}]}]}
        self.assertEqual(sc.parse_airport(json.dumps(mac))[0], "Doma")
        hidden = json.dumps(mac).replace("Doma", "<redacted>")  # recent macOS hides the name
        self.assertEqual(sc.parse_airport(hidden), ("", "spairport_security_mode_wpa3_personal"))


class Probes(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeRouter)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_port(self):
        self.assertEqual(sc.port_state("127.0.0.1", self.port), "open")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.assertIn(sc.port_state("127.0.0.1", s.getsockname()[1]), ("closed", "silent"))

    def test_blocked_by_system_is_never_safe(self):
        s = bare()
        s._add_devices([("127.0.0.1", "box", "a4:00:00:00:00:01")])
        denied = OSError(sc.errno.EHOSTUNREACH, "No route to host")
        with mock.patch.object(sc.socket, "create_connection", side_effect=denied), \
                mock.patch.object(sc.socket.socket, "sendto", side_effect=denied, create=True):
            self.assertEqual(s.access()["state"], "blocked")
            for cid in ("port-23", "admin", "dev-127.0.0.1"):
                self.assertEqual(s.shoot(cid)["verdict"], "unknown", cid)

    def test_mac_router_alone_is_not_access(self):
        s = bare()
        s.ip, s.gateway, s.subnet = "192.168.1.10", "192.168.1.1", ipaddress.ip_network("192.168.1.0/24")
        denied = OSError(sc.errno.EHOSTUNREACH, "No route to host")
        for system, error, state in (("Darwin", denied, "blocked"), ("Darwin", None, "ok"), ("Windows", denied, "ok")):
            with mock.patch.object(sc, "port_state", return_value="open"), \
                    mock.patch.object(sc.platform, "system", return_value=system), \
                    mock.patch.object(sc.socket.socket, "sendto", side_effect=error, create=True):
                self.assertEqual(s.access()["state"], state, (system, error))

    def test_devices_found_when_arp_is_empty(self):  # macOS 27 returns an empty table
        s = bare("192.168.1.1")
        s.ip, s.subnet = "192.168.1.10", ipaddress.ip_network("192.168.1.0/24")
        state = lambda ip, port: {"192.168.1.20": "closed", "192.168.1.21": "unreachable"}.get(ip, "silent")
        with mock.patch.object(sc, "run", return_value=""), mock.patch.object(sc.platform, "system", return_value="Darwin"), \
                mock.patch.object(sc.socket.socket, "sendto", create=True), mock.patch.object(sc.time, "sleep"), \
                mock.patch.object(sc, "ping_all", return_value={"192.168.1.30"}), \
                mock.patch.object(sc, "port_state", side_effect=state), mock.patch.object(sc.Scanner, "_name", return_value=""):
            found = s.discover()
        self.assertEqual([c["ip"] for c in found], ["192.168.1.20", "192.168.1.30"])
        self.assertFalse(found[0]["private_mac"])

    def test_shots_decide_how_much_is_tested(self):
        for shots in (3, 7, 15):
            s = bare()
            s.choose_shots(shots)
            self.assertEqual(len(s.plan), 3 * shots)
        for wrong in (2, 16, "7", True, None):
            self.assertRaises(ValueError, bare().choose_shots, wrong)
        for shots, ports in ((7, len(sc.DEVICE_PORTS)), (8, len(sc.ALL_DEVICE_PORTS))):
            s = bare()
            s.choose_shots(shots)
            s._add_devices([("127.0.0.1", "box", None)])
            with mock.patch.object(sc, "port_state", return_value="closed") as probe:
                s.shoot("dev-127.0.0.1")
            self.assertEqual(probe.call_count, ports)

    def test_wire_shows_real_traffic(self):
        s = bare()
        with mock.patch.object(sc, "port_state", return_value="closed"):
            res, wire = s.recorded(s.shoot, "port-23")
        self.assertEqual(wire[0]["text"]["en"], "TCP connect 127.0.0.1:23")
        self.assertIn("refused", wire[1]["text"]["en"])
        self.assertEqual(res["verdict"], "blocked")

    def test_mappings_read_only(self):
        FakeRouter.seen.clear()
        found = bare()._mappings("http://127.0.0.1:%d/desc.xml" % self.port)
        self.assertEqual(found, ["TCP 8443 → 192.168.1.9"])
        self.assertEqual({p for p, _ in FakeRouter.seen}, {"/ctl"})
        self.assertTrue(all("#GetGenericPortMappingEntry" in a for _, a in FakeRouter.seen))

    def test_device_shot(self):
        s = bare()
        s._add_devices([("127.0.0.1", "box", "a4:00:00:00:00:01")])
        with mock.patch.dict(sc.DEVICE_PORTS, {self.port: ("Telnet", sc.HIGH)}, clear=True), \
                mock.patch.dict(sc.ALL_DEVICE_PORTS, {self.port: ("Telnet", sc.HIGH)}):
            r = s.shoot("dev-127.0.0.1")
        self.assertEqual((r["verdict"], r["severity"], s.score()), ("pierced", "high", 75))


if __name__ == "__main__":
    unittest.main()
