# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from . import models
from . import tools


def post_load():
    tools.llm_patch.install_llm_patch()


post_load()
