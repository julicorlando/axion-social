from django.test import TestCase
from django.urls import reverse

from apps.core.templatetags.axion import simple_markdown


class TextosJuridicosTests(TestCase):
    def test_paginas_publicadas_sem_rascunho(self):
        for name, must in (("core:privacy", "63.358.036/0001-61"), ("core:terms", "Carpina/PE"),
                           ("core:data_deletion", "contato@applanner.com.br")):
            r = self.client.get(reverse(name))
            self.assertContains(r, must)
            self.assertNotContains(r, "Rascunho")
            self.assertNotContains(r, "[definir")
        self.assertContains(self.client.get(reverse("core:terms")), 'href="/privacidade/"')

    def test_markdown_links_seguros(self):
        html = simple_markdown("[ok](/privacidade/) [x](javascript:alert(1)) <b>")
        self.assertIn('href="/privacidade/"', html)
        self.assertNotIn('href="javascript', html)
        self.assertIn("&lt;b&gt;", html)
