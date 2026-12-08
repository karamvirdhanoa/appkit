"""The test project's addresses as development mode routes them, for the development
email check's tests. The laptop's own address list never includes the check.

Lifted from the journal's `tests/mt1_first_slice/dev_urls.py` at `6ef01aa`, with
import-only changes (the kit's test project in place of the journal's project).
"""

from appkit.web.urls import development_patterns
from kitproject.urls import urlpatterns as laptop_patterns

urlpatterns = [*laptop_patterns, *development_patterns()]
