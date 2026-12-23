"""GeoMinePlan - interactive open-pit and stope design check.

Drag a pit floor, underground stopes or tunnels (decline, drives, shafts) in 3D and get tonnes, grade, revenue and
cost, with a red / yellow / green flag on every pit wall (slope angles, berms, margin), every stope wall (Mathews
stability, pillars, margin) and every tunnel leg (grade, bends, clearance, standoff).
"""

from .config import Commodity, GeotechDomain, PlanConfig, load_config
from .design import PitDesign, Sector, build_pit_surface
from .development import DevConfig, DevEvaluation, Item, Profile, evaluate_development, seed_development
from .evaluate import Evaluation, evaluate, evaluate_surface
from .grid import Grid
from .optimize import floor_from_shell, max_closure, nested_pits
from .project import Project, demo_project, load_project
from .stope import Stope, StopeConfig, StopeEvaluation, evaluate_stopes, mathews, seed_stopes

__version__ = "0.10.0"
__all__ = ["Commodity", "DevConfig", "DevEvaluation", "Evaluation", "Item", "Profile", "evaluate_development",
           "seed_development", "GeotechDomain", "Grid", "PitDesign", "PlanConfig", "Project", "Sector",
           "Stope", "StopeConfig", "StopeEvaluation", "build_pit_surface", "demo_project", "evaluate",
           "evaluate_stopes", "evaluate_surface", "floor_from_shell", "max_closure", "nested_pits", "load_config", "load_project", "mathews", "seed_stopes"]
