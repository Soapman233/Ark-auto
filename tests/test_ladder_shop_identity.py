"""N17 shop OCR regressions with the actual box coordinates and scores."""

from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock

from tools import ladder_shop_identity as identity


HEYAK = "chess_char_4_18_a"
SKADI = "chess_char_3_11_a"
FACES = {"char_4027_heyak": [HEYAK], "char_263_skadi": [SKADI]}


def ocr(text, score, box):
    return Obj(text=text, score=score, box=box)


def resolve(result, rows, *, x=479, cached=True, faces=FACES):
    read = Obj(card_identity=lambda *args, **kwargs: result)
    identity._install(read)
    identity._install(read)
    cache = Obj(nodes={("Shop.ConfirmBuyText", "roi"): True} if cached else {})
    frame = Obj(attach=lambda _: {"aroundName": [-8, -24, 24, 57]},
                rows=Mock(return_value=rows), _ladder_vision=cache)
    out = read.card_identity(frame, [x, 672, 119, 32], "labels", face_roi=[], faces=faces)
    return out, frame


class ShopIdentityTests(unittest.TestCase):
    def test_game03_round12_and_game04_round10(self):
        for x, confidence, text, box in [
                (642, .980260, .999542, [636, 671, 57, 25]),
                (479, .980336, .999602, [473, 671, 58, 25])]:
            rows = [ocr("斯卡蒂", text, box), ocr("突袭", .999, [x, 648, 29, 10])]
            for face, cached in [(confidence, False), (.980240, True)]:
                out, frame = resolve((HEYAK, "", face), rows, x=x, cached=cached)
                self.assertEqual(out, (None, "斯卡蒂", None))
                frame.rows.assert_called_once_with("Shop.ConfirmBuyText", roi=[x-8, 648, 143, 57],
                                                   fallback_unfiltered=True)

    def test_game04_round12_true_positive(self):
        rows = [ocr("精准", .965783, [471, 648, 35, 11]), ocr("霍尔海雅", .999976, [473, 671, 73, 25])]
        self.assertEqual(resolve((HEYAK, "", .999880), rows)[0], (None, "霍尔海雅", None))

    def test_no_reassignment_by_score_or_weak_ocr(self):
        for rows in ([], [ocr("斯卡蒂", .89, [473, 671, 58, 25])],
                     [ocr("斯卡蒂", .999, [473, 648, 58, 10])],
                     [ocr("斯卡蒂", .999, [633, 671, 58, 25])],
                     [ocr("斯卡帝", .999, [473, 671, 58, 25])],
                     [ocr(n, .999, [473, 671, 58, 25]) for n in ["斯卡蒂", "霍尔海雅"]]):
            self.assertEqual(resolve((HEYAK, "", .9802), rows)[0], (None, "", None))

    def test_no_extra_ocr_on_unaffected_cards_and_strong_observations(self):
        for result in ((None, "霍尔海雅", None), (SKADI, "", .92), ("other", "", .3),
                       (HEYAK, "", .999826)):
            out, frame = resolve(result, [], cached=False)
            self.assertEqual(out, result)
            frame.rows.assert_not_called()

    def test_high_face_score_can_be_corrected_at_preflight(self):
        rows = [ocr("斯 卡蒂", .999, [473, 671, 58, 25])]
        self.assertEqual(resolve((HEYAK, "", .99999), rows)[0], (None, "斯卡蒂", None))
        ambiguous = {**FACES, "char_263_skadi": [SKADI, "dup"]}
        self.assertEqual(resolve((HEYAK, "", .98), rows, faces=ambiguous)[0], (None, "", None))


if __name__ == "__main__":
    unittest.main()
