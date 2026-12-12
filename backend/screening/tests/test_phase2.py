from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from screening.imports import import_resumes
from screening.models import Criterion, CriterionRevision, Resume, SourceImport, SourceRecord, Workspace


class ImportTests(TestCase):
    def setUp(self):
        # Command-line imports go to the single local owner's resume workspace.
        self.workspace = Workspace.objects.create(owner=get_user_model().objects.create_user(username="owner"))
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "candidate.docx"

    def write_resume(self, text):
        from docx import Document
        doc = Document(); doc.add_paragraph(text); doc.save(self.path)

    def test_docx_import_preserves_source_and_is_idempotent(self):
        self.write_resume("Built Python APIs.\nWorked with a team.")
        original = self.path.read_bytes()
        self.assertEqual(import_resumes(self.path)["created"], 1)
        self.assertEqual(import_resumes(self.path)["reused"], 1)
        self.assertEqual(Resume.objects.count(), 1)
        self.assertIn("Built Python APIs", Resume.objects.get().resume_text)
        self.assertEqual(Resume.objects.get().name, "candidate")
        self.assertEqual(bytes(SourceImport.objects.get().original_file), original)
        self.assertEqual(SourceRecord.objects.get().raw["filename"], "candidate.docx")
        self.assertEqual(Criterion.objects.count(), 0)

    def test_empty_resume_rejected_without_database_write(self):
        self.write_resume("")
        with self.assertRaises(ValueError): import_resumes(self.path)
        self.assertEqual(Resume.objects.count(), 0)
        self.assertEqual(SourceImport.objects.count(), 0)

    def test_directory_import_validates_all_before_writing(self):
        self.write_resume("Python experience")
        other = self.path.parent / "empty.docx"
        from docx import Document
        Document().save(other)
        with self.assertRaises(ValueError): import_resumes(self.path.parent)
        self.assertEqual(Resume.objects.count(), 0)

    def test_identical_files_in_one_directory_are_imported_once(self):
        self.write_resume("Built Python APIs")
        (self.path.parent / "copy.docx").write_bytes(self.path.read_bytes())
        self.assertEqual(import_resumes(self.path.parent), {"files": 2, "created": 1, "reused": 1})
        self.assertEqual(Resume.objects.count(), 1)

    def test_scanned_pdf_without_text_is_rejected(self):
        from pypdf import PdfWriter
        pdf = PdfWriter(); pdf.add_blank_page(width=300, height=400)
        path = self.path.with_suffix('.pdf')
        with path.open('wb') as output:
            pdf.write(output)
        with self.assertRaisesRegex(ValueError, 'no extractable text'):
            import_resumes(path)
        self.assertEqual(Resume.objects.count(), 0)


@override_settings(DEV_AUTO_LOGIN=False)
class UploadApiTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="owner", password="test-password-only")
        Workspace.objects.create(owner=owner)
        self.client.force_login(owner)

    def docx(self, name, text):
        from docx import Document
        document = Document()
        if text:
            document.add_paragraph(text)
        output = BytesIO()
        document.save(output)
        return SimpleUploadedFile(name, output.getvalue(), content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    def test_upload_imports_files_and_reuses_identical_bytes(self):
        alex = self.docx("alex.docx", "Built APIs")
        original = alex.read()
        alex.seek(0)
        response = self.client.post("/api/resumes/upload/", {"files": [alex, self.docx("sam.docx", "Led a team")]})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"files": 2, "created": 2, "reused": 0})
        self.assertEqual(self.client.get("/api/resumes/").json()["total"], 2)
        self.assertEqual(bytes(SourceImport.objects.get(filename="alex.docx").original_file), original)
        response = self.client.post("/api/resumes/upload/", {"files": [SimpleUploadedFile("alex.docx", original)]})
        self.assertEqual(response.json(), {"files": 1, "created": 0, "reused": 1})
        self.assertEqual(Resume.objects.count(), 2)

    def test_invalid_file_rejects_whole_upload(self):
        response = self.client.post("/api/resumes/upload/", {"files": [self.docx("valid.docx", "Built APIs"), self.docx("empty.docx", "")]})
        self.assertEqual(response.status_code, 400)
        self.assertIn("no extractable text", response.json()["error"])
        self.assertEqual(Resume.objects.count(), 0)
        self.assertEqual(SourceImport.objects.count(), 0)

    def test_pdf_upload_extracts_text(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=400)
        font = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }))
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 320 Td (Built APIs) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        output = BytesIO()
        writer.write(output)
        response = self.client.post("/api/resumes/upload/", {"files": [SimpleUploadedFile("alex.pdf", output.getvalue(), content_type="application/pdf")]})
        self.assertEqual(response.status_code, 201)
        self.assertIn("Built APIs", Resume.objects.get().resume_text)

    def test_upload_requires_file_and_authentication(self):
        self.assertEqual(self.client.post("/api/resumes/upload/", {}).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.post("/api/resumes/upload/", {"files": [self.docx("alex.docx", "Built APIs")]}).status_code, 401)
        self.assertEqual(Resume.objects.count(), 0)


@override_settings(DEV_AUTO_LOGIN=False)
class ApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="owner", password="test-password-only")
        self.workspace = Workspace.objects.create(owner=self.user)
        self.other = get_user_model().objects.create_user(username="other", password="other-password-only")
        Workspace.objects.create(owner=self.other)
        self.client.force_login(self.user)
        self.value = {"name": "Outcomes", "instruction": "Yes if measured.", "strict": True}

    def post(self, path, data):
        return self.client.post(path, data, content_type="application/json")

    def test_backend_root_redirects_to_frontend(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "http://127.0.0.1:5173/")

    def test_blank_rubric_and_revision_roundtrip_across_sessions(self):
        self.assertEqual(self.client.get("/api/criteria/").json(), {"criteria": []})
        response = self.post("/api/criteria/", self.value)
        self.assertEqual(response.status_code, 201)
        path = f'/api/criteria/{response.json()["id"]}/'
        revised = {"name": "Renamed", "instruction": "Yes if a baseline is included.", "strict": True, "expected_version": 1}
        self.assertEqual(self.post(path, revised).status_code, 200)
        fresh_client = Client(); fresh_client.force_login(self.user)
        revisions = fresh_client.get(path).json()["revisions"]
        self.assertEqual(len(revisions), 2)
        self.assertEqual(revisions[0]["name"], "Outcomes")
        self.assertTrue(revisions[0]["strict"])
        self.assertEqual(revisions[1]["name"], "Renamed")
        self.assertTrue(revisions[1]["strict"])
        self.assertTrue(revisions[1]["created_at"])

    def test_stale_edit_and_validation_do_not_create_revisions(self):
        id = self.post("/api/criteria/", self.value).json()["id"]
        path = f"/api/criteria/{id}/"
        self.assertEqual(self.post(path, {**self.value, "expected_version": 1}).status_code, 200)
        self.assertEqual(self.post(path, {**self.value, "expected_version": 1}).status_code, 409)
        for bad in [{**self.value, "name": " "}, {**self.value, "strict": "false"}, {**self.value, "strict": False}, {**self.value, "instruction": ""}, []]:
            self.assertEqual(self.post("/api/criteria/", bad).status_code, 400)
        self.assertEqual(CriterionRevision.objects.count(), 2)

    def test_workspace_access_and_authentication(self):
        id = self.post("/api/criteria/", self.value).json()["id"]
        path = f"/api/criteria/{id}/"
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/criteria/").json()["criteria"], [])
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.post(path, {**self.value, "expected_version": 1}).status_code, 404)
        self.client.logout()
        for url in ["/api/criteria/", path, "/api/resumes/"]:
            self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.post("/api/criteria/", self.value).status_code, 401)

    def test_login_logout_and_csrf_with_real_middleware(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get("/api/session/").json()["csrfToken"]
        credentials = {"username": "owner", "password": "test-password-only"}
        self.assertEqual(client.post("/api/login/", credentials, content_type="application/json").status_code, 403)
        response = client.post("/api/login/", credentials, content_type="application/json", HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN="http://127.0.0.1:5173")
        self.assertEqual(response.status_code, 200)
        new_token = response.json()["csrfToken"]
        self.assertNotEqual(new_token, token)
        self.assertEqual(client.get("/api/session/").json()["user"], "owner")
        self.assertEqual(client.post("/api/criteria/", self.value, content_type="application/json").status_code, 403)
        self.assertEqual(client.post("/api/criteria/", self.value, content_type="application/json", HTTP_X_CSRFTOKEN=new_token, HTTP_ORIGIN="http://127.0.0.1:5173").status_code, 201)
        self.assertEqual(client.post("/api/logout/", {}, content_type="application/json", HTTP_X_CSRFTOKEN=new_token, HTTP_ORIGIN="http://127.0.0.1:5173").status_code, 200)
        self.assertEqual(client.get("/api/criteria/").status_code, 401)

    def test_resume_api_allowlist_pagination_and_search(self):
        a = Resume.objects.create(workspace=self.workspace, source_key="a", name="Alpha", resume_text="Python experience", filename="alpha.pdf")
        Resume.objects.create(workspace=self.workspace, source_key="b", name="Beta", resume_text="React experience", filename="beta.docx")
        source = SourceImport.objects.create(sha256="0" * 64, filename="source.csv", original_file=b"source", row_count=1)
        SourceRecord.objects.create(source=source, resume=a, row_number=1, raw={"Screening judgement": "exclude", "Relevance rating (0-5)": "0.1"})
        result = self.client.get("/api/resumes/?limit=1&offset=0").json()
        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["resumes"]), 1)
        self.assertEqual(self.client.get("/api/resumes/?q=Beta").json()["resumes"][0]["name"], "Beta")
        detail = self.client.get(f"/api/resumes/{a.pk}/").json()
        self.assertEqual(set(detail), {"id", "name", "resume_text", "resume_html", "filename", "metadata"})
        self.assertNotIn("exclude", str(result))
        for url in ["/api/resumes/?limit=0", "/api/resumes/?offset=-1", "/api/resumes/?limit=bad"]:
            self.assertEqual(self.client.get(url).status_code, 400)


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=True)
class LocalAutoLoginTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="dev")
        self.workspace = Workspace.objects.create(owner=self.user)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8000")

    def test_opens_existing_workspace_and_keeps_csrf_and_session(self):
        response = self.client.get("/api/session/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["user"], "dev")
        self.assertEqual(data["workspace"]["id"], str(self.workspace.pk))
        self.assertTrue(data["autoLogin"])
        session_key = self.client.session.session_key
        self.client.get("/api/session/")
        self.assertEqual(self.client.session.session_key, session_key)
        value = {"name": "Outcomes", "instruction": "Yes if measured.", "strict": True}
        self.assertEqual(self.client.post("/api/criteria/", value, content_type="application/json").status_code, 403)
        self.assertEqual(self.client.post("/api/criteria/", value, content_type="application/json",
                                         HTTP_X_CSRFTOKEN=data["csrfToken"], HTTP_ORIGIN="http://127.0.0.1:5173").status_code, 201)
        fresh = Client(HTTP_HOST="127.0.0.1:8000")
        fresh.get("/api/session/")
        self.assertEqual(fresh.get("/api/criteria/").json()["criteria"][0]["revisions"][0]["name"], "Outcomes")
        self.assertEqual(Workspace.objects.count(), 1)

    def test_disabled_or_non_debug_requires_sign_in(self):
        for setting in [{"DEV_AUTO_LOGIN": False}, {"DEBUG": False}]:
            with self.subTest(setting=setting), self.settings(**setting):
                data = self.client.get("/api/session/").json()
                self.assertIsNone(data["user"])
                self.assertFalse(data["autoLogin"])
                self.assertEqual(self.client.get("/api/criteria/").status_code, 401)

    @override_settings(ALLOWED_HOSTS=["127.0.0.1", "share.example"])
    def test_remote_and_forwarded_requests_do_not_auto_login(self):
        for headers in [
            {"REMOTE_ADDR": "192.168.1.2"}, {"HTTP_HOST": "share.example"},
            {"HTTP_X_FORWARDED_FOR": "192.168.1.2"},
            {"HTTP_X_FORWARDED_HOST": "share.example"}, {"HTTP_FORWARDED": "for=192.168.1.2"},
        ]:
            with self.subTest(headers=headers):
                data = self.client.get("/api/session/", **headers).json()
                self.assertIsNone(data["user"])
                self.assertFalse(data["autoLogin"])

    def test_missing_inactive_or_multiple_workspaces_require_explicit_setup(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.client.get("/api/session/").status_code, 503)
        self.user.is_active = True
        self.user.save()
        other = get_user_model().objects.create_user(username="other")
        Workspace.objects.create(owner=other)
        self.assertEqual(self.client.get("/api/session/").status_code, 409)
        self.assertNotIn("_auth_user_id", self.client.session)
        Workspace.objects.all().delete()
        self.assertEqual(self.client.get("/api/session/").status_code, 503)
