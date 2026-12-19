"""Pagination used by every list endpoint.

One class everywhere keeps the response shape uniform for the frontend:
``{count, next, previous, results}``. ``page_size`` is client-tunable but hard
capped, so a client cannot turn a list endpoint into a full table scan.
"""

from rest_framework.pagination import PageNumberPagination


class DefaultPagination(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response_schema(self, schema):
        """Document the real envelope instead of DRF's untyped default."""
        return {
            "type": "object",
            "required": ["count", "results"],
            "properties": {
                "count": {"type": "integer", "example": 123},
                "next": {
                    "type": "string",
                    "nullable": True,
                    "format": "uri",
                    "example": "https://api.example.com/api/v1/menu/items/?page=3",
                },
                "previous": {
                    "type": "string",
                    "nullable": True,
                    "format": "uri",
                    "example": "https://api.example.com/api/v1/menu/items/?page=1",
                },
                "results": schema,
            },
        }
