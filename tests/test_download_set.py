"""Download_Set 选择规则的测试（需求 2.5、2.6）。"""

from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.downloader import WEIGHT_EXTENSIONS, select_download_set

# 文件名的后缀部分。最后一个 "." 之后的部分是扩展名，所以 ".safetensors.index.json" 的扩展名是 ".json"。
_ENDINGS = st.sampled_from(list(WEIGHT_EXTENSIONS) + [
    ".json", ".txt", ".model", ".py", ".md", "", ".SAFETENSORS", ".Bin",
    ".safetensors.index.json", ".bin.index.json", ".safetensors.bak"])
_STEMS = st.text(st.sampled_from("abcXYZ019_-"), min_size=1, max_size=6)
_DIRS = st.sampled_from(["", "sub/", "a/b/", "onnx/", "weights.bin/"])


def _extension(ending: str) -> str:
    return "." + ending.rsplit(".", 1)[1] if ending else ""


# Feature: llm-execution-framework, Property 7: Download_Set 选择规则
@settings(max_examples=100)
@given(entries=st.lists(st.tuples(_DIRS, _STEMS, _ENDINGS), max_size=15),
       repeats=st.lists(st.integers(min_value=0, max_value=14), max_size=5))
def test_property_7_download_set_rule(entries, repeats):
    """验证 2.5、2.6：Download_Set 是全部非 Weight_File，加上一种扩展名的全部 Weight_File；
    有 .safetensors 文件时这种扩展名是 .safetensors，否则是 .bin。

    仓库常同时提供 .safetensors 和 .bin 两套权重。两套都下载会使下载量翻倍；
    漏下非权重文件（config.json、tokenizer 文件、*.index.json）会使 Backend 无法加载模型。
    扩展名区分大小写，并且只看文件名的最后一个扩展名，目录名中的 ".bin" 不算扩展名。
    """
    paths = [d + stem + ending for d, stem, ending in entries]
    extensions = {d + stem + ending: _extension(ending) for d, stem, ending in entries}
    paths += [paths[i] for i in repeats if i < len(paths)]

    chosen = ".safetensors" if ".safetensors" in extensions.values() else ".bin"
    expected = {path for path, ext in extensions.items()
                if ext not in WEIGHT_EXTENSIONS or ext == chosen}

    result = select_download_set(paths)
    assert set(result) == expected
    # 结果中每个文件都在 L 中、只出现一次，并保持 L 中第一次出现的顺序。
    assert len(result) == len(set(result))
    first_index = {path: paths.index(path) for path in result}
    assert result == sorted(result, key=first_index.__getitem__)
