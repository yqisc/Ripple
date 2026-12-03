import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from gantry_camera import open_hand, closed_fist, servo_gesture

class ReferenceGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy as np
        path=Path(__file__).parent/'fixtures/working_hand_pipeline.py.txt'
        tree=ast.parse(path.read_text())
        selected=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('joint_angle','is_open_hand','is_closed_fist')]
        cls.namespace={'np':np}
        # Only the three pure geometry functions are compiled; module imports,
        # serial discovery and VideoCapture in the supplied script never run.
        exec(compile(ast.Module(body=selected,type_ignores=[]),str(path),'exec'),cls.namespace)

    def test_geometry_and_gesture_precedence_match_working_source(self):
        width,height=640,480
        opened=[(100.,200.)]*21
        for m,p,d,t in ((5,6,7,8),(9,10,11,12),(13,14,15,16),(17,18,19,20)):
            x=m*10.;opened[m],opened[p],opened[d],opened[t]=(x,150),(x,120),(x,100),(x,80)
        fist=list(opened)
        for m,p,d,t in ((5,6,7,8),(9,10,11,12),(13,14,15,16),(17,18,19,20)):
            x=m*10.;fist[m],fist[p],fist[d],fist[t]=(x,150),(x,120),(x+20,140),(x+2,145)
        for points in (opened,fist,[(100.,100.)]*21):
            hand=[SimpleNamespace(x=x/width,y=y/height) for x,y in points]
            expected_open=self.namespace['is_open_hand'](hand,width,height)
            expected_fist=self.namespace['is_closed_fist'](hand,width,height)
            self.assertEqual(open_hand(points),expected_open)
            self.assertEqual(closed_fist(points),expected_fist)
            for gesture in ('Open_Palm','Closed_Fist','Thumb_Up','Thumb_Down','None'):
                expected='H' if expected_open else ('L' if expected_fist or gesture in ('Closed_Fist','Thumb_Up','Thumb_Down') else None)
                self.assertEqual(servo_gesture(points,gesture,.9),expected)
