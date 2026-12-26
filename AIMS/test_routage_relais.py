import os
import unittest
from unittest.mock import patch

from providers import structured_request, trace_calls
from test_relais_503 import panne_cloud


class RelaisTests(unittest.TestCase):
    def test_deux_503_puis_reponse_locale(self):
        config = {"AIMS_LLM_PROVIDER":"gemini", "AIMS_LLM_FALLBACKS":"groq,ollama"}
        with patch.dict(os.environ, config), patch("providers.cloud_request", panne_cloud), \
             patch("providers.local_request", return_value='{"ok":true}') as local, trace_calls() as trace:
            model, value = structured_request({}, {"type":"object","required":["ok"]}, "Test")
        self.assertTrue(model.startswith("ollama/"))
        local.assert_called_once()
        self.assertEqual([entry["resultat"] for entry in trace], ["HTTP 503", "HTTP 503", "réponse validée"])

    def test_hors_schema_puis_second_cloud(self):
        config = {"AIMS_LLM_PROVIDER":"gemini", "AIMS_LLM_FALLBACKS":"groq,ollama"}
        with patch.dict(os.environ, config), patch("providers.cloud_request", side_effect=['{}','{"ok":true}']), \
             patch("providers.local_request") as local:
            model, _ = structured_request({}, {"type":"object","required":["ok"]}, "Test")
        self.assertTrue(model.startswith("groq/"))
        local.assert_not_called()

    def test_cible_processus_inadaptee(self):
        from investigation import investigate
        data = {"profil":"Réseau", "indices":{}}
        case = {"description":"www.google.com ne s’ouvre plus", "kind":"Autre"}
        for bad_target in ("processus", "www.google.com"):
            answer = {"demandes":[{"outil":"processus","cible":bad_target,"raison":"Trouver le PID"}],
                      "question":"Quel processus ?"}
            with patch("investigation.choose",return_value=("ollama/test",answer)), \
                 patch("investigation.read",return_value={"statut":"OK","mesures":{}}) as read:
                investigate(case, None, data)
            read.assert_called_once_with("connectivite", "", case, None)
            self.assertEqual(data["question"], "")

    def test_ollama_reponse_hors_schema(self):
        with patch.dict(os.environ, {"AIMS_LLM_PROVIDER":"ollama","AIMS_LLM_FALLBACKS":""}), \
             patch("providers.local_request",return_value='{"ok":1}'):
            with self.assertRaises(ValueError):
                structured_request({}, {"type":"object","properties":{"ok":{"type":"boolean"}}}, "Test")
