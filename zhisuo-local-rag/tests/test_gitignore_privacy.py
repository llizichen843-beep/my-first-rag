"""隐私忽略规则回归测试。

真实语料验证的忽略规则必须写在知索自己的 .gitignore 里，而不是只靠
上层仓库根目录的 .gitignore：否则把 zhisuo-local-rag/ 整体搬到独立
仓库后，eval/local/ 里的真实语料、问题集与报告会失去保护，一次
``git add .`` 就可能误提交个人资料。

这里只断言规则文本存在；规则是否真的被 git 识别，另由
``git check-ignore`` 对合成路径验证（见 docs/V1_RELEASE_CHECKLIST.md）。
"""

import unittest
from pathlib import Path

GITIGNORE = Path(__file__).resolve().parent.parent / ".gitignore"


def _rules() -> list[str]:
    lines = GITIGNORE.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines
            if line.strip() and not line.strip().startswith("#")]


class GitignorePrivacyTest(unittest.TestCase):
    def test_eval_local_is_ignored(self):
        self.assertIn("eval/local/", _rules())

    def test_private_question_sets_are_ignored(self):
        self.assertIn("*.private.jsonl", _rules())

    def test_local_databases_and_logs_are_ignored(self):
        rules = _rules()
        self.assertIn("*.db", rules)
        self.assertIn("*.log", rules)


if __name__ == "__main__":
    unittest.main()
