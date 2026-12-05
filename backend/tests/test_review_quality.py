import pytest

from app.buyer_agent import Assessment
from app.exclusions import exclusion_evidence, exclusion_status
from app.matching import local_review
from eval import datasets, report, review_rubric, runner


def item(title, description=''):
    return {'id': 'one', 'title': title, 'description': description, 'tags': []}


def spec(required, *excluded):
    return {'keywords': [required], 'excluded_keywords': list(excluded), 'preferences': []}


def output(required, title, verdict='MATCH'):
    return {'item_id': 'one', 'verdict': verdict, 'questions': [],
            'evidence': [{'criterion': required, 'quote': title}]}


@pytest.mark.parametrize('required,excluded,title,verdict', [
    ('耳机', '入耳式', '耳机，型号不明', 'UNCERTAIN'),
    ('耳机', '入耳式', '头戴式降噪耳机', 'MATCH'),
    ('耳机', '入耳式', '入耳式耳机', 'NO_MATCH'),
    ('耳机', '入耳式', '半入耳式耳机', 'UNCERTAIN'),
    ('耳机', '入耳式', '耳机，不确定是不是入耳式', 'UNCERTAIN'),
    ('耳机', '入耳式', '非入耳式耳机', 'MATCH'),
    ('耳机', '入耳式', '耳机，不是头戴式', 'UNCERTAIN'),
    ('显示器', '曲面屏', '24 寸 1080P 显示器', 'UNCERTAIN'),
    ('显示器', '曲面屏', '27 寸平面显示器', 'MATCH'),
    ('显示器', '曲面屏', '显示器，曲面屏未知', 'UNCERTAIN'),
    ('显示器', '曲面屏', '曲面显示器', 'NO_MATCH'),
    ('鼠标', '游戏鼠标', '静音无线鼠标', 'UNCERTAIN'),
    ('鼠标', '游戏鼠标', '鼠标，附赠游戏鼠标垫', 'UNCERTAIN'),
    ('鼠标', '游戏鼠标', '非 游戏鼠标', 'MATCH'),
    ('自行车', '电动车', '山地自行车', 'UNCERTAIN'),
    ('自行车', '电动车', '电动自行车', 'NO_MATCH'),
    ('自行车', '电动车', '非电动自行车', 'MATCH'),
    ('台灯', '频闪', '无频闪台灯', 'MATCH'),
    ('台灯', '频闪', '台灯，状态正常', 'UNCERTAIN'),
])
def test_review_modes_agree_on_explicit_and_unresolved_exclusions(required, excluded, title, verdict):
    intent, product = spec(required, excluded), item(title)
    checks = (local_review(intent, product),
              Assessment.checked(output(required, title), product, intent))
    for checked in checks:
        assert checked.verdict == verdict
        if verdict == 'UNCERTAIN':
            assert any(excluded in q for q in checked.questions)
        if verdict == 'NO_MATCH':
            assert checked.evidence[0].criterion == excluded


def test_grounded_late_mention_with_variable_whitespace():
    description = '早' * 300 + '游 戏鼠标，八成新'
    state, quote = exclusion_evidence('游戏鼠标', ['鼠标', description])
    assert state == 'present'
    assert quote in description and len(quote) <= 160 and '游 戏鼠标' in quote
    assert exclusion_status('游戏鼠标', ['游戏', '鼠标']) == 'unknown'
    assert exclusion_status('MacBook Air M1', ['MacBook Pro M1']) == 'unknown'
    assert exclusion_status('M1', ['M10']) == 'unknown'
    assert exclusion_status('无线', ['蓝牙鼠标']) == 'present'
    assert exclusion_status('无线', ['非蓝牙鼠标']) == 'unknown'
    assert exclusion_status('高数', ['高等数学教材']) == 'present'
    assert exclusion_status('教材', ['高等数学教材答案册']) == 'unknown'
    assert exclusion_status('AirPods Pro 2', ['AirPods Pro 2 保护壳']) == 'unknown'


def test_missing_exclusion_cannot_by_itself_reject_candidate():
    intent, title = spec('耳机', '入耳式'), '耳机'
    for claim in ('入耳式', '耳机'):
        result = Assessment.checked(output(claim, title, 'NO_MATCH'), item(title), intent)
        assert result.verdict == 'UNCERTAIN'
        assert '入耳式' in ''.join(result.questions)


def test_wrong_product_still_rejected_even_if_exclusion_unknown():
    title = '蓝牙音箱'
    result = Assessment.checked(output('耳机', title, 'NO_MATCH'), item(title), spec('耳机', '入耳式'))
    assert result.verdict == 'NO_MATCH'


def test_one_unknown_and_one_explicit_exclusion_conflict():
    intent, title = spec('耳机', '入耳式', '无线'), '无线耳机'
    result = Assessment.checked(output('耳机', title, 'UNCERTAIN'), item(title), intent)
    assert result.verdict == 'NO_MATCH' and result.evidence[0].criterion == '无线'


def test_v5_relabels_confirmation_without_removing_candidates():
    current = datasets.load_rows('2.4')
    previous = datasets.load_rows('2.4', version=datasets.V4)
    changed = set()
    assert len(current) == len(previous) == 30
    for row, before in zip(current, previous):
        assert row['id'] == before['id'] and row['input'] == before['input'] and row['split'] == before['split']
        assert row['rubric'] == review_rubric.VERSION
        if row['gold'] != before['gold']:
            assert before['gold']['verdict'] == 'MATCH'
            assert row['gold'] == {**before['gold'], 'verdict': 'UNCERTAIN'}
            assert 'pending review' in row['annotator'] and row['adjudicator'] is None
            assert row['rationale'] and row['stratum'] == 'insufficient'
            changed.add(int(row['id'].split('-')[1]))
        conditions = row['input']['intent']['excluded_keywords']
        product = row['input']['item']
        source = [product['title'], product['description'], *product['tags']]
        statuses = {exclusion_status(term, source) for term in conditions}
        if 'present' in statuses:
            assert row['gold']['verdict'] == 'NO_MATCH'
        elif 'unknown' in statuses and row['stratum'] != 'wrong_item':
            assert row['gold']['verdict'] == 'UNCERTAIN'
    assert changed == {1, 3, 5, 11, 13, 14, 24, 26, 29}


def test_candidate_metrics_include_failures_and_count_both_visible_verdicts():
    examples = [('MATCH', 'UNCERTAIN'), ('UNCERTAIN', 'MATCH'), ('UNCERTAIN', 'NO_MATCH'),
                ('UNCERTAIN', None), ('NO_MATCH', 'UNCERTAIN'), ('NO_MATCH', 'MATCH')]
    rows = [{'rubric': review_rubric.VERSION, 'gold': {'verdict': gold},
             'stratum': 'exclusion' if i == 4 else 'other', 'input': {'item': item('耳机')}}
            for i, (gold, _) in enumerate(examples)]
    results = [{'ok': bool(p), 'output': {'verdict': p} if p else None, 'latency_ms': 1}
               for _, p in examples]
    scores = runner.summarize_review(rows, results)
    assert scores['match_recall'] == 0
    assert scores['candidate_count'] == 4 and scores['candidate_retained_count'] == 2
    assert scores['candidate_recall'] == .5 and scores['candidate_miss_count'] == 2
    assert scores['candidate_rejected_count'] == 1 and scores['candidate_unavailable_count'] == 1
    assert scores['false_display_count'] == 2 and scores['hard_exclusion_false_display_count'] == 1
    assert scores['uncertain_overconfirmation_count'] == 1
    assert scores['uncertain_without_question_count'] == 2
    assert 'candidate_miss' in report._verdict('2.4', rows[2], results[2])[1]
    assert 'hard_exclusion_false_display' in report._verdict('2.4', rows[4], results[4])[1]
    assert runner.summarize_review(rows[4:], results[4:])['candidate_recall'] is None
    with pytest.raises(ValueError):
        runner.summarize_review(rows, results[:-1])
    for row in rows:
        row.pop('rubric')
    legacy = runner.summarize_review(rows, results)
    assert 'candidate_recall' not in legacy and legacy['exclusion_false_accept'] == 1
    assert all(legacy[k] == scores[k] for k in legacy)
