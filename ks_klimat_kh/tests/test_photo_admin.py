from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from catalog.models import CatalogProduct
from ks_klimat_kh.tests.factories import create_product


class PhotoAdminTests(TestCase):
    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(get_user_model().objects.create_superuser("boss", "boss@example.com", "pass"))
        self.products = [create_product("PLA-M35"), create_product("PLA-M50")]
        self.url = reverse("admin:catalog_catalogproduct_changelist")
        self.data = {"action": "set_photo", "_selected_action": [product.pk for product in self.products]}

    def upload(self, content=None, name="pla.png", **data):
        if content is None:
            buffer = BytesIO()
            Image.new("RGB", (4, 4)).save(buffer, "PNG")
            content = buffer.getvalue()
        photo = SimpleUploadedFile(name, content, content_type="image/png")
        return self.client.post(self.url, self.data | {"save_photo": "1", "photo": photo} | data)

    def test_one_photo_is_set_for_the_whole_series(self):
        self.assertContains(self.client.post(self.url, self.data), "PLA-M50")
        self.assertEqual(self.upload().status_code, 302)
        names = {CatalogProduct.objects.get(pk=product.pk).main_image.name for product in self.products}
        self.assertEqual(len(names), 1)
        self.assertTrue(names.pop())
        self.assertNotContains(self.client.get(self.url, {"photo": "no"}), "PLA-M35")

    def test_replaced_photo_leaves_the_gallery(self):
        product = create_product("PLA-M60", main_image="old.png")
        for name in ("old.png", "side.png"):
            product.images.create(image=name)
        self.upload(_selected_action=[product.pk])
        self.assertEqual([image.image.name for image in product.images.all()], ["side.png"])

    def test_long_file_name_fits_the_field(self):
        self.upload(name="f" * 150 + ".png")
        photo = CatalogProduct.objects.get(pk=self.products[0].pk).main_image.name
        self.assertTrue(photo)
        self.assertLessEqual(len(photo), 100)

    @override_settings(DATA_UPLOAD_MAX_NUMBER_FIELDS=20)
    def test_photo_for_every_page_of_the_list(self):
        for number in range(30):
            create_product(f"PUZ-{number}")
        data = {"_selected_action": self.products[0].pk, "select_across": "1"}
        page = self.client.post(self.url, self.data | data).content.decode()
        self.assertIn('name="select_across" value="1"', page)
        self.assertEqual(page.count('name="_selected_action"'), 1)
        self.upload(**data)
        self.assertFalse(CatalogProduct.objects.filter(main_image=None).exists())

    def test_broken_file_is_rejected(self):
        self.assertEqual(self.upload(b"not an image").status_code, 200)
        self.assertFalse(CatalogProduct.objects.exclude(main_image="").exclude(main_image=None).exists())
