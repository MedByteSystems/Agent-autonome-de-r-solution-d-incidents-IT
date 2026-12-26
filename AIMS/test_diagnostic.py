import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import diagnostic
import monitor
import network_checks as net
import probes
from evidence_match import fingerprint
from workflow import verify_action


class TargetedEvidence(unittest.TestCase):
    def test_hosts_exact_name_comment_aliases_and_utf16(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder,"hosts")
            for encoding in ("ascii","utf-8-sig","utf-16"):
                p.write_text("# ::1 www.google.com\n127.0.0.1 other.invalid WWW.GOOGLE.COM.\n"
                             "192.0.2.9 www.google.com.invalid\n",encoding=encoding)
                result = net.read_hosts(p,"www.google.com")
                self.assertEqual(result["entrees"],["127.0.0.1"])
                self.assertFalse(result["marque_demo"])
                self.assertFalse(result["empreinte"])
            self.assertNotEqual(net.read_hosts(p.with_name("absent"),"www.google.com")["etat"],"lu")

    def test_changed_or_ambiguous_hosts_never_written(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder,"hosts")
            line = b"127.0.0.1 www.google.com # AIMS_TEST\r\n"
            for raw,digest in ((line,"wrong"),(line*2,hashlib.sha256(line*2).hexdigest()),
                               (b"# ordinary",hashlib.sha256(b"# ordinary").hexdigest())):
                p.write_bytes(raw)
                with p.open("r+b") as f, self.assertRaises(ValueError):
                    net.comment_test_entry(f,digest)
                self.assertEqual(raw,p.read_bytes())

    @unittest.skipUnless(os.name=="nt","Ouverture exclusive Win32 testable sur Windows")
    def test_windows_open_existing_testfile_and_preserve(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder,"hosts")
            p.write_bytes(b"127.0.0.1 www.google.com # AIMS_TEST\r\n")
            digest=net.read_hosts(p,"www.google.com")["empreinte"]
            with net.exclusive_hosts(p) as stream:
                net.comment_test_entry(stream,digest)
            self.assertEqual(net.read_hosts(p,"www.google.com")["entrees"],[])

    def test_scope_and_separate_probe(self):
        with patch.dict(os.environ,{"AIMS_DIAGNOSTIC_SITES":"www.google.com,www.microsoft.com"}):
            self.assertEqual(net.site_context("www.test.invalid tombe, www.google.com marche"),
                             ("www.test.invalid","www.google.com"))
            self.assertEqual(net.site_context("www.google.com"),("www.google.com","www.microsoft.com"))
            with patch("network_checks.resolve") as dns:
                self.assertEqual(net.probe_site("intranet.invalid")["etat"],"hors périmètre")
                dns.assert_not_called()
            with patch("network_checks.resolve",return_value=(["127.0.0.1"],"")), patch("socket.create_connection") as connect:
                result=net.probe_site("www.google.com")
                self.assertIsNone(result["https"])
                self.assertEqual(result["etat"],"adresse locale ou réservée")
                connect.assert_not_called()

    def test_positive_resolution_and_http_separately_required(self):
        option={"action":"RESTORE_TEST_HOST","cible":"www.google.com"}
        for ips,https,code,ok in [(["127.0.0.1"],True,200,False),(["8.8.8.8"],False,None,False),
                                   (["8.8.8.8"],True,500,False),(["8.8.8.8"],True,204,True)]:
            obs={"hosts":{"etat":"lu","entrees":[]},"cible":{"site":option["cible"],"adresses":ips,"https":https,"code":code}}
            self.assertEqual(verify_action(option,{},{"reseau":{"mesures":obs}})[0],ok)

    def test_default_site_is_only_a_witness(self):
        case={"kind":"Réseau","description":"Wi-Fi sans accès à Internet","source":"MANUAL"}
        obs={"reseau":{"mesures":{"cible":{"site":"www.google.com","adresses":["127.0.0.1"]},
              "hosts":{"etat":"lu","entrees":["127.0.0.1"],"marque_demo":True}}}}
        sig=diagnostic.classify(case,obs,{})
        self.assertEqual(sig["code"],"hosts_temoin")
        self.assertEqual(diagnostic.auto_option(sig,obs)["action"],"EXAMEN")

    def test_multiple_volumes_match_reported_drive(self):
        sys={"volumes":[{"volume":"C:\\","utilise_pct":98},{"volume":"D:\\","utilise_pct":12}]}
        samples={"systeme":{"mesures":sys}}
        case={"kind":"Disque","description":"Le lecteur D: est lent."}
        self.assertIsNone(fingerprint(case,samples,{"disque":95}))
        case["description"]="Le lecteur C: est plein."
        self.assertEqual(fingerprint(case,samples,{"disque":95})["cible"],"C:\\")

    def test_windows_xml_retains_fault_not_account(self):
        raw='''<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event"><System>
        <Provider Name="Application Error"/><EventID>1000</EventID><Level>2</Level>
        <TimeCreated SystemTime="2025-01-01T10:01:00Z"/></System>
        <EventData><Data Name="AppName">dessin.exe</Data><Data Name="ExceptionCode">c0000005</Data>
        <Data Name="TargetUserName">user-test</Data></EventData></Event>'''.encode("utf-16")
        item=probes.parse_events(raw)[0]
        self.assertEqual((item["AppName"],item["ExceptionCode"]),("dessin.exe","c0000005"))
        self.assertNotIn("user-test",str(item))

    def test_scrub_provider_packet(self):
        facts=diagnostic.clean_for_model({"empreinte":"valeur-private","pid":12,"note":r"Bearer abcd contact a@foo.example C:\Users\personne\Desktop"})
        self.assertEqual(set(facts),{"note"})
        for token in ("abcd","personne","a@foo.example"):
            self.assertNotIn(token,facts["note"])


class MonitoringTests(unittest.TestCase):
    def test_network_and_print_need_distinct_measurements(self):
        state=monitor.Monitoring()
        cfg=dict(monitor.db.DEFAULTS, site_suivi="www.google.com",consecutives=2,surveiller_spouleur=True)
        with patch("monitor.probes.metrics",return_value={"cpu":1,"ram":1,"disque":1}), \
                patch("monitor.health_ok",return_value=True),patch("monitor.spooler_stopped",return_value=True), \
                patch("monitor.probe_site",return_value={"etat":"adresse locale ou réservée"}) as check, \
                patch("monitor.allowed_sites",return_value=(cfg["site_suivi"],)),patch("monitor.db.create") as create:
            state.tick(cfg)
            self.assertFalse(create.called)
            state.tick(cfg)
            self.assertEqual([c.kwargs["capteur"] for c in create.call_args_list],["Spooler"])
            self.assertEqual(check.call_count,1)
            state.next_site=0
            state.tick(cfg)
            self.assertEqual([c.kwargs["capteur"] for c in create.call_args_list],["Spooler","https:www.google.com"])
            state.next_site=0
            state.tick(cfg)
            self.assertEqual(create.call_count,2)


if __name__=="__main__":
    unittest.main()
