import unittest
from unittest.mock import patch

import investigation
from windows_actions import can_start
from workflow import profile


class AdaptiveTests(unittest.TestCase):
    def test_literal_and_ambiguous_sound(self):
        self.assertEqual(profile({"kind":"Autre","description":"je n entend plus de son sur mon pc"}),"Audio")
        self.assertEqual(profile({"kind":"Autre","description":"Il ouvre son document."}),"Autre")

    def test_tool_budget_duplicate_and_unknown(self):
        data={"indices":{},"profil":"Autre"}
        req=lambda name:{"outil":name,"raison":"Examiner","cible":""}
        response={"demandes":[req("inconnu"),req("volumes"),req("volumes")],"question":""}
        with patch("investigation.choose",return_value=("fixture",response)),patch("investigation.read",return_value={"statut":"OK","mesures":{"volumes":[]}}) as read:
            investigation.investigate({"kind":"Autre","description":"incident"},None,data)
        self.assertEqual(read.call_count,1)
        self.assertEqual(data["profil"],"Disque")

    def test_no_unrelated_memory_as_audio_evidence(self):
        refs=investigation.evidence_index({"systeme":{"mesures":{"ram":83.2,"sortie_audio":{"muet":True}}}},"Audio")
        self.assertIn("muet",str(refs))
        self.assertNotIn("83.2",str(refs))

    def test_unapproved_service(self):
        with patch.dict("os.environ",{"AIMS_SERVICES_REPARABLES":"Audiosrv"}):
            self.assertFalse(can_start("UnrelatedService"))

if __name__=="__main__":
    unittest.main()
