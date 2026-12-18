import importlib.util
import pathlib
import unittest
spec=importlib.util.spec_from_file_location("collector",pathlib.Path(__file__).with_name("collect.py"))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

NOW=1766102400
def row(**over):
    base=dict(title="Oracle Applications DBA",company="Example employer",location="Germany",
        url="https://jobs.smartrecruiters.com/Example/1",listed_at=NOW,
        description="3–5 years of Oracle experience and RMAN. Internal note: do not republish my prose.",
        score=99,status="approved",visa_evidence="personal",applicant="private")
    return dict(base,**over)

class PublicRuleTests(unittest.TestCase):
    def test_public_fields_and_derived_requirements_only(self):
        result=c.normalized(row(),NOW)
        self.assertEqual(set(result),{"title","company","location","url","description","listed_at"})
        self.assertIn("RMAN",result["description"])
        self.assertIn("3–5 years",result["description"])
        self.assertNotIn("do not republish",result["description"])
    def test_rejects_old_non_oracle_and_external_link(self):
        self.assertIsNone(c.normalized(row(listed_at=1),NOW))
        self.assertIsNone(c.normalized(row(title="Database DBA",description="PostgreSQL only."),NOW))
        self.assertIsNone(c.normalized(row(url="https://jobs.smartrecruiters.com@evil.example/"),NOW))
    def test_does_not_restrict_public_geo_to_private_user_choices(self):
        self.assertEqual(c.normalized(row(location="Boston, MA"),NOW)["location"],"Boston, MA")
