import ast
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
TREE = ast.parse((ROOT / 'sfc_gallery.py').read_text())
RENDER = next(ast.literal_eval(x.value) for x in TREE.body if isinstance(x, ast.Assign) and any(isinstance(k, ast.Name) and k.id == 'RENDER_FRAME' for k in x.targets))
GUARD = next(x for x in TREE.body if isinstance(x, ast.FunctionDef) and x.name == 'stage_rendered_tile')


class SeasonalSelection(unittest.TestCase):
    def test_renderer_reads_the_actual_active_view(self):
        # The live sfShowMap reads SF.view, not SF.views.auto.
        js = r'''
const assert = require('node:assert/strict');
const SF = {view:{mode:'auto',ti:0,kind:'c'},views:{},cards:new Map([['old',1]])};
let output=null;
const document={getElementById:()=>({replaceChildren(){output=null},querySelector(){return output}})};
async function sfShowMap(){ output={src:SF.view.ti+'|'+SF.view.kind}; }
const render=RENDER;
(async()=>{
 for(const ti of [0,1]) for(const k of ['c','mean','skill','m1','m10']){
  assert.equal(await render([ti,k]),ti+'|'+k);
  assert.equal(SF.view,SF.views.auto);
  assert.equal(SF.cards.size,0);
 }
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(['node', '-'], input=js.replace('RENDER', RENDER), text=True, check=True)

    def test_duplicates_fail_closed_before_publishing_row(self):
        direct = {}
        exec(compile(ast.Module(body=[GUARD], type_ignores=[]), str(ROOT), 'exec'), direct)
        stage = direct['stage_rendered_tile']
        tiles = {}
        kw = dict(lang='fa', par='prcp', month=1)
        stage(tiles, 'control', b'control', kind='c', **kw)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            stage(tiles, 'control', b'control', kind='skill', **kw)
        self.assertEqual(tiles, {'control': b'control'})
        stage(tiles, 'skill', b'skill', kind='skill', **kw)
        self.assertEqual(len(tiles), 2)

    def test_missing_canvas_is_not_accepted(self):
        js = r'''
const assert = require('node:assert/strict');
const SF={views:{},cards:new Map()};
const document={getElementById:()=>({replaceChildren(){},querySelector(){return null}})};
async function sfShowMap(){}
(async()=>{await assert.rejects((RENDER)([1,'mean']), /No rendered seasonal map/);})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(['node', '-'], input=js.replace('RENDER', RENDER), text=True, check=True)
