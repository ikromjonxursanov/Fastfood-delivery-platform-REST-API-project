import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

URL = reverse("v1:core:health")


class TestRequestID:
    def test_every_response_carries_a_correlation_id(self, api):
        response = api.get(URL)

        assert len(response["X-Request-ID"]) == 32

    def test_each_request_gets_a_distinct_id(self, api):
        assert api.get(URL)["X-Request-ID"] != api.get(URL)["X-Request-ID"]

    def test_an_inbound_id_is_propagated(self, api):
        """A trace started at the edge must survive into our logs."""
        response = api.get(URL, HTTP_X_REQUEST_ID="edge-trace-123")

        assert response["X-Request-ID"] == "edge-trace-123"

    @pytest.mark.parametrize(
        "hostile",
        [
            "has space",
            "new\nline",
            "semi;colon",
            "x" * 65,
            "",
        ],
    )
    def test_a_malformed_inbound_id_is_replaced(self, api, hostile):
        """The id reaches log output, so it must not be able to forge log lines."""
        response = api.get(URL, HTTP_X_REQUEST_ID=hostile)

        assert response["X-Request-ID"] != hostile
        assert len(response["X-Request-ID"]) == 32
