# SPDX-License-Identifier: LGPL-2.1-or-later

"""Unit test entry point for the Tensile Membrane & Tent Engineering module."""

from tensile_test.test_tensile_core import TestTensileCore  # noqa: F401
from tensile_test.test_tensile_fea import TestTensileFea  # noqa: F401
from tensile_test.test_tensile_patterning import TestTensilePatterning  # noqa: F401
from tensile_test.test_wind_rigging_compliance import TestWindRiggingCompliance  # noqa: F401
from tensile_test.test_stretch_tent import TestStretchTentWorkspace  # noqa: F401
from tensile_test.test_stretch_knitted_physics import TestStretchKnittedPhysics  # noqa: F401
from tensile_test.test_stretch_sun_and_field import TestStretchSunAndField  # noqa: F401
from tensile_test.test_stretch_tentbook import TestStretchTentbookAndPatchRigging  # noqa: F401
from tensile_test.test_parametric_surface import TestParametricMembraneSurface  # noqa: F401
from tensile_test.test_freeform_rigging_and_multipole import TestFreeformRiggingAndMultipole  # noqa: F401
from tensile_test.test_formfinder_and_mesher import TestFormfinderAndMesher  # noqa: F401
from tensile_test.test_two_workbenches_and_gmail_specs import TestTwoWorkbenchesAndGmailSpecs  # noqa: F401
from tensile_test.test_geodesic_dome import TestGeodesicDomeWorkbench  # noqa: F401
