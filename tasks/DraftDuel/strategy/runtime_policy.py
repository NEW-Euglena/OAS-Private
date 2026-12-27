"""Use simulation weights when the visible cards resolve to full templates."""
from itertools import combinations, product

from module.logger import logger
from tasks.DraftDuel.strategy import lineup
from tasks.DraftDuel.strategy.panel_weights import model, template_for


def _pick_options(offers, team, template_keys):
    """将模板权重乘 100 换算为本地规则分，模板不全时回退规则。"""
    if isinstance(template_keys, dict):
        candidates = [(name, template_for(name, template_keys.get(name))) for name in offers if name not in team]
        if candidates and all(row for _, row in candidates):
            return [lineup.Pick(name, 100 * row['draft'], ('第 50 轮模板选卡权重', row['key']), ())
                    for name, row in candidates]
    return lineup._rank_picks(offers, team)


def choose_pick(owner, offers, team=(), *, template_keys=None):
    team = tuple(team)
    return lineup.best_pick(_pick_options(tuple(offers), team, template_keys), team)


def choose_pair(own, peer):
    """队长比较双方当轮候选。只有一张可识别卡时仍允许完成选卡。"""
    def options(offer, other):
        team = offer['picks']
        visible = list(dict.fromkeys(n for n in offer['names'] if n and n not in team))
        fresh = [n for n in visible if n not in other['picks']]
        return _pick_options(fresh or visible, team, offer.get('template_keys'))

    left, right = options(own, peer), options(peer, own)
    if len(left) == len(right) == 1 and left[0].name == right[0].name:
        # 两侧的本地补位规则可能都只保留同一张牌，重新评估各自剩余选项。
        for choices, offer in ((left, own), (right, peer)):
            rest = [n for n in offer['names'] if n and n != choices[0].name and n not in offer['picks']]
            if rest:
                choices.extend(_pick_options(rest, offer['picks'], offer.get('template_keys')))
    current = own['picks'] + peer['picks']
    late = own['number'] >= 4
    before = sum(lineup.conflicts(current, drafting=True, late=late).values())
    pairs = []
    for a, b in product(left, right):
        costs = lineup.conflicts((*current, a.name, b.name), drafting=True, late=late)
        score = a.score + b.score + before - sum(costs.values())
        pairs.append((a.name != b.name, score, a.name, b.name, costs))
    distinct, score, a, b, costs = max(pairs, key=lambda p: p[:2])
    reason = f'队长联合选卡：{a}、{b}'
    if not distinct:
        reason += '，双方仅识别到同名卡'
    if costs:
        reason += '，' + '、'.join(f'{label} -{cost}' for label, cost in costs.items())
    return a, b, score, reason


def _rows(names, transcript):
    if isinstance(transcript, dict):
        transcript = transcript.values()
    keys = {row.get('pick'): row.get('template_key') for row in transcript if isinstance(row, dict)}
    return {name: template_for(name, keys.get(name)) for name in names}


def _score(rows):
    data, _ = model()
    vectors = [row['vector'] for row in rows]
    pair_scores = [sum(x * sum(m * y for m, y in zip(axis, b)) for x, axis in zip(a, data['matrix']))
                   for a, b in combinations(vectors, 2)]
    return (data['intercept'] + sum(row['bias'] for row in rows) / len(rows)
            + (sum(pair_scores) / len(pair_scores) if pair_scores else 0.))


def _lineups(names, locked, size):
    return [group for group in combinations(names, size) if set(locked).issubset(group)]


def _field_adjustment(names, field_weights):
    """沿用双方冻结的上阵加分，将规则分折算到矩阵分的量级。"""
    weights = sum(field_weights.get(name, 0.) for name in names) if field_weights else 0.
    return (weights - sum(lineup.conflicts(names).values())) / 100


def _log_composition(names):
    counts = lineup.composition_counts(names)
    tags = [f'{label}×{counts[tag]}' for tag, label in lineup.ROLE_LABELS.items() if counts[tag]]
    total = sum(counts[tag] for tag in lineup.ROLE_LABELS)
    logger.info(f'DraftDuel 阵容标签 {len(tags)}/7 类、共 {total} 个 | {", ".join(tags)} | '
                f'保护合计×{counts["protect"]} | 多样性分 {lineup.role_diversity_score(counts):+.3f}')


def plan_lineup(owner, available, *, team_size=3, locked=(), field_weights=None):
    available, locked = tuple(available), tuple(locked)
    rows = _rows(available, getattr(owner, '_draft_transcript', {}))
    if team_size == 3 and rows and all(rows.values()):
        groups = _lineups(available, locked, team_size)
        if groups:
            best = max(groups, key=lambda group: _score([rows[name] for name in group])
                       + _field_adjustment(group, field_weights))
            logger.info(f'DraftDuel 原始矩阵单人阵容：{best}')
            return best
    return lineup.plan_lineup(available, team_size=team_size, locked=locked,
                              field_weights=field_weights)


def plan_duel_lineup(owner, own, mate, *, locked=(), mate_locked=(), field_weights=None):
    own, mate, locked, mate_locked = tuple(own), tuple(mate), tuple(locked), tuple(mate_locked)
    local = getattr(owner, '_draft_transcript', {})
    peer = getattr(owner, '_draft_peer_transcript', ())
    config = getattr(getattr(getattr(owner, 'config', None), 'draft_duel', None), 'draft_duel_config', None)
    from tasks.DraftDuel.config import DraftMatchMode
    if getattr(config, 'match_mode', None) == DraftMatchMode.MEMBER:
        local, peer = peer, local
    own_rows, mate_rows = _rows(own, local), _rows(mate, peer)
    if own_rows and mate_rows and all(own_rows.values()) and all(mate_rows.values()):
        choices = [(a, b) for a, b in product(_lineups(own, locked, 3), _lineups(mate, mate_locked, 3))
                   if len(set(a + b)) == 6]
        if choices:
            def score(choice):
                a, b = choice
                counts = lineup.composition_counts(a + b)
                coverage = lineup.minimum_role_coverage(counts)
                # 先保住基础角色覆盖。同等覆盖下，只有一名输出时适度让位给双输出。
                damage_cost = .06 if counts['damage'] == 1 else 0.
                return coverage, (_score([own_rows[n] for n in a] + [mate_rows[n] for n in b])
                                  + lineup.role_diversity_score(counts)
                                  + _field_adjustment(a + b, field_weights) - damage_cost)
            best = max(choices, key=score)
            logger.info(f'DraftDuel 原始矩阵联合阵容：{best}')
            _log_composition(best[0] + best[1])
            return best
    best = lineup.plan_duel_lineup(own, mate, locked=locked, mate_locked=mate_locked,
                                   field_weights=field_weights, prioritize_minimum_roles=True)
    _log_composition(best[0] + best[1])
    return best
