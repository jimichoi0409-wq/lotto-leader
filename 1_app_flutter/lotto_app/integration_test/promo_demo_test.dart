// 홍보 쇼츠 촬영용 자동 시연 (앱 출시 빌드에는 포함되지 않습니다)
//
// 6_promo_video/make_shorts.py 가 에뮬레이터에서 이 시연을 실행하면서 화면을 녹화합니다.
// 단계마다 "PROMO_EVT {...}" 를 로그로 남기고, PC 프로그램은 그 시각에 맞춰
// 설명 상자·터치 표시를 영상에 넣습니다. 시각은 기기 시계(ms) 기준입니다.
//
// 시연 순서 (2026-12-13 사용자 지정)
//   ① 언어 선택 창을 열어 그 언어를 고름
//   ② 복권 선택 창을 열어 그 나라 복권을 고름
//   ③ 천천히 내려가 포함할 숫자 1개, 제외할 숫자 1~3개를 고르고 적용
//   ④ 천천히 내려가 패턴 필터 8개 ~ 전체 선택 (앞 8개는 하나씩 적용, 나머지는 한 번에)
//   ⑤ 추출 개수(10·15·20·25 중 하나)를 넣고 번호 추출 → 보내기(공유) 창
// 고르는 번호·필터·개수는 PROMO_SEED 로 정해져 날마다 다른 영상이 됩니다.
//
// 직접 실행 (보통은 make_shorts.py 가 대신 실행):
//   flutter drive --profile --driver=test_driver/integration_test.dart
//     --target=integration_test/promo_demo_test.dart
//     --dart-define=PROMO_LANG=ko --dart-define=PROMO_SEED=1 --dart-define=SCREENSHOT_MODE=true

import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show rootBundle;
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:lotto_app/l10n/app_localizations.dart';
import 'package:lotto_app/main.dart' as app;
import 'package:lotto_app/ui/onboarding_page.dart' show languageNames;
import 'package:shared_preferences/shared_preferences.dart';

const String lang = String.fromEnvironment('PROMO_LANG', defaultValue: 'ko');
const int seed = int.fromEnvironment('PROMO_SEED', defaultValue: 1);

/// 언어별로 보여 줄 그 나라의 대표 복권
const Map<String, String> localGame = {
  'ko': 'kr645',
  'en': 'powerball',
  'es': 'euromillions',
  'fr': 'fr_loto',
  'de': 'eurojackpot',
  'ja': 'jp_loto6',
  'vi': 'vn_mega645',
  'pt': 'br_megasena',
};

/// games.json 순서 (복권 선택 목록의 순서와 같음)
const List<String> gameOrder = [
  'kr645',
  'powerball',
  'megamillions',
  'ca649',
  'euromillions',
  'eurojackpot',
  'fr_loto',
  'jp_loto6',
  'jp_loto7',
  'br_megasena',
  'vn_mega645',
];

/// 필터를 켰을 때 남은 조합이 이보다 적어지면 그 필터는 되돌립니다 (추출할 조합이 남도록).
const int minKeep = 200;

/// 기기 시계 (ms). PC 프로그램은 녹화 시작 때 같은 시계(date +%s%N)를 읽어 맞춥니다.
double _nowMs() => DateTime.now().microsecondsSinceEpoch / 1000;

void evt(String key, [Map<String, Object?> extra = const {}]) {
  // print 는 logcat(flutter 태그)으로 나갑니다.
  // ignore: avoid_print
  print('PROMO_EVT ${jsonEncode({'k': key, 'u': _nowMs(), ...extra})}');
}

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  binding.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;

  testWidgets('promo demo ($lang)', (tester) async {
    final t = lookupAppLocalizations(Locale(lang));
    final rng = Random(seed);

    // 시작은 다른 언어·다른 복권으로 열어서, ①②에서 바뀌는 모습이 보이게 합니다.
    final startLang = lang == 'en' ? 'ko' : 'en';
    final startGame = localGame[lang] == 'kr645' ? 'powerball' : 'kr645';
    final prefs = await SharedPreferences.getInstance();
    await prefs.clear();
    await prefs.setString('languageCode', startLang);
    await prefs.setString(
      'userProfile',
      jsonEncode({
        'nickname': 'Demo',
        'createdAt': DateTime.now().toIso8601String(),
      }),
    );
    await prefs.setString('gameId', startGame);

    app.main();

    Future<void> hold(int ms) async {
      await tester.pump();
      await Future<void>.delayed(Duration(milliseconds: ms));
      await tester.pump();
    }

    Future<void> waitFor(Finder f, {int seconds = 90}) async {
      final end = DateTime.now().add(Duration(seconds: seconds));
      while (DateTime.now().isBefore(end)) {
        await hold(200);
        if (f.evaluate().isNotEmpty) return;
      }
      throw TestFailure('화면 요소를 찾지 못함: $f');
    }

    int remaining() {
      final f = find.byType(app.CountUpNumber);
      if (f.evaluate().isEmpty) return -1;
      return tester.widget<app.CountUpNumber>(f.first).value;
    }

    /// 계산이 끝나고 숫자 애니메이션이 멈출 때까지 기다립니다.
    Future<int> settle({int minMs = 1200}) async {
      await hold(minMs);
      final end = DateTime.now().add(const Duration(seconds: 60));
      var last = remaining();
      while (DateTime.now().isBefore(end)) {
        await hold(350);
        final busy = find.byType(CircularProgressIndicator).evaluate().isNotEmpty;
        final now = remaining();
        if (!busy && now == last && now >= 0) break;
        last = now;
      }
      await hold(400);
      return remaining();
    }

    Future<void> tap(Finder f, String key, [Map<String, Object?> extra = const {}]) async {
      final c = tester.getCenter(f.first);
      evt('tap', {'x': c.dx, 'y': c.dy, 'for': key, ...extra});
      await tester.tapAt(c);
      await tester.pump();
    }

    Future<void> tapBarrier() async {
      await tester.tapAt(const Offset(12, 12));
      await hold(600);
    }

    Future<void> scrollTo(Finder f, {double alignment = 0.0, int ms = 900}) async {
      await Scrollable.ensureVisible(
        tester.element(f.first),
        alignment: alignment,
        duration: Duration(milliseconds: ms),
        curve: Curves.easeInOutCubic,
      );
      await hold(250);
    }

    /// 포함·제외 칸의 "적용" (first) / 패턴 필터 머리글의 "적용" (last)
    Finder applyButton({required bool pattern}) {
      final all = find.widgetWithText(ElevatedButton, t.apply);
      return pattern ? all.last : all.first;
    }

    /// 번호판(포함·제외 숫자 고르기 창)에서 숫자 하나 누르기
    Future<void> tapNumber(int n) async {
      final cell = find.descendant(of: find.byType(GridView), matching: find.text('$n'));
      await scrollTo(cell, alignment: 0.5, ms: 300);
      await tap(cell, 'num');
      await hold(550);
    }

    // ---------------- 준비: 앱과 당첨번호 DB 가 뜰 때까지 ----------------
    await waitFor(find.byType(app.CountUpNumber));
    await settle(minMs: 3000);
    final size = tester.view.physicalSize;
    evt('meta', {
      'dpr': tester.view.devicePixelRatio,
      'w': size.width,
      'h': size.height,
      'lang': lang,
      'game': localGame[lang],
      'seed': seed,
    });
    evt('ready'); // PC 프로그램이 이 신호를 보고 녹화를 시작합니다.
    await hold(2500);
    evt('open', {'n': remaining()});
    await hold(1500);

    // ---------------- ① 언어 선택 ----------------
    evt('step', {'i': 1});
    await hold(2700);
    await tap(find.byIcon(Icons.language_rounded), 'lang');
    await hold(1600);
    final langItem = find.text(languageNames[lang]!);
    await waitFor(langItem, seconds: 5);
    await scrollTo(langItem, alignment: 0.5, ms: 500);
    await hold(500);
    await tap(langItem, 'pickLang');
    await hold(2000);

    // ---------------- ② 복권 선택 ----------------
    evt('step', {'i': 2});
    await hold(2700);
    await tap(find.byIcon(Icons.arrow_drop_down_rounded), 'games');
    await hold(1300);
    final games = jsonDecode(await rootBundle.loadString('assets/games/games.json'));
    final list = (games is List ? games : games['games']) as List;
    final g = list.firstWhere((x) => x['id'] == localGame[lang]);
    final gameName = (g['name'][lang] ?? g['name']['en']) as String;
    final mainMax = (g['main']['max'] as num).toInt();
    final sheetList = find.descendant(
      of: find.byType(BottomSheet),
      matching: find.byType(Scrollable),
    );
    final pos = tester.state<ScrollableState>(sheetList.first).position;
    await pos.animateTo(
      pos.maxScrollExtent,
      duration: const Duration(milliseconds: 2200),
      curve: Curves.easeInOut,
    );
    await hold(400);
    final idx = gameOrder.indexOf(localGame[lang]!);
    await pos.animateTo(
      pos.maxScrollExtent * idx / (gameOrder.length - 1),
      duration: const Duration(milliseconds: 1300),
      curve: Curves.easeInOut,
    );
    final tile = find.ancestor(
      of: find.descendant(of: find.byType(BottomSheet), matching: find.text(gameName)),
      matching: find.byType(ListTile),
    );
    await waitFor(tile, seconds: 5);
    await scrollTo(tile, alignment: 0.5, ms: 500);
    await hold(500);
    await tap(tile, 'pickGame');
    final count = await settle();
    evt('gamePicked', {'n': count});
    await hold(1000);

    // ---------------- ③ 포함할 숫자 1개 · 제외할 숫자 1~3개 ----------------
    final pool = List<int>.generate(mainMax, (i) => i + 1)..shuffle(rng);
    final includeNum = pool.first;
    final excludeNums = pool.sublist(1, 2 + rng.nextInt(3))..sort();
    evt('step', {'i': 3});
    final incRow = find.text(t.includeRow);
    await scrollTo(incRow, alignment: 0.3, ms: 1800); // 천천히 내려가기
    await hold(1300);
    {
      final before = remaining();
      await tap(incRow, 'includeRow');
      await hold(1100);
      await tapNumber(includeNum);
      await hold(500);
      await tapBarrier();
      await tap(find.text(t.excludeRow), 'excludeRow');
      await hold(1100);
      for (final n in excludeNums) {
        await tapNumber(n);
      }
      await hold(500);
      await tapBarrier();
      await tap(applyButton(pattern: false), 'apply');
      final after = await settle();
      evt('incexDone', {
        'from': before,
        'to': after,
        'inc': [includeNum],
        'exc': excludeNums,
      });
      await hold(1500);
    }

    // ---------------- ④ 패턴 필터: 8개 ~ 전체 선택 (2026-12-13 사용자 지정) ----------------
    // 앞의 8개는 하나씩 켜고 그때마다 '적용' (남은 조합이 줄어드는 모습).
    // 8개보다 많이 고른 날은 나머지를 빠르게 켠 뒤 한 번에 '적용', 전체를 고른 날은 '전체 선택' 칸으로.
    final checkboxes = find.byType(Checkbox);
    evt('step', {'i': 4});
    await scrollTo(checkboxes.first, alignment: 0.0, ms: 1800); // 천천히 내려가기
    await hold(1500);
    final rows = checkboxes.evaluate().length - 1; // 0번은 "전체 선택"
    final order = List<int>.generate(rows, (i) => i + 1)..shuffle(rng);
    final want = rows <= 8 ? rows : 8 + rng.nextInt(rows - 8 + 1); // 8 ~ 전체
    final oneByOne = order.take(min(want, 8)).toList()..sort();
    final startCount = remaining();
    var applied = 0;
    for (final i in oneByOne) {
      final box = checkboxes.at(i);
      final before = remaining();
      await scrollTo(box, alignment: 0.35, ms: 650);
      await tap(box, 'check');
      await hold(350);
      await scrollTo(checkboxes.first, alignment: 0.0, ms: 650);
      await tap(applyButton(pattern: true), 'apply');
      var after = await settle(minMs: 900);
      if (after < minKeep) {
        // 남는 조합이 너무 적으면 이 필터는 되돌립니다.
        await scrollTo(box, alignment: 0.35, ms: 400);
        await tester.tapAt(tester.getCenter(box.first));
        await scrollTo(checkboxes.first, alignment: 0.0, ms: 400);
        await tester.tapAt(tester.getCenter(applyButton(pattern: true).first));
        after = await settle(minMs: 900);
        evt('filterUndo', {'from': before, 'to': after});
        continue;
      }
      applied++;
      evt('filter', {'i': applied, 'from': before, 'to': after});
      await hold(500);
    }
    if (want >= rows && rows > 8) {
      // 전체 선택
      final before = remaining();
      await scrollTo(checkboxes.first, alignment: 0.0, ms: 400);
      await tap(checkboxes.first, 'checkAll');
      await hold(900);
      await tap(applyButton(pattern: true), 'apply');
      var after = await settle(minMs: 900);
      if (after < minKeep) {
        await tester.tapAt(tester.getCenter(checkboxes.first));
        await tester.tapAt(tester.getCenter(applyButton(pattern: true).first));
        after = await settle(minMs: 900);
        applied = 0;
        evt('filterUndo', {'from': before, 'to': after});
      } else {
        applied = rows;
        evt('filterAll', {'from': before, 'to': after});
      }
    } else if (want > 8) {
      // 나머지를 빠르게 켜고 한 번에 적용
      final rest = order.skip(8).take(want - 8).toList()..sort();
      final before = remaining();
      for (final i in rest) {
        await scrollTo(checkboxes.at(i), alignment: 0.45, ms: 300);
        await tap(checkboxes.at(i), 'check');
        await hold(150);
      }
      await scrollTo(checkboxes.first, alignment: 0.0, ms: 700);
      await tap(applyButton(pattern: true), 'apply');
      var after = await settle(minMs: 900);
      if (after < minKeep) {
        for (final i in rest) {
          await scrollTo(checkboxes.at(i), alignment: 0.45, ms: 150);
          await tester.tapAt(tester.getCenter(checkboxes.at(i)));
        }
        await scrollTo(checkboxes.first, alignment: 0.0, ms: 300);
        await tester.tapAt(tester.getCenter(applyButton(pattern: true).first));
        after = await settle(minMs: 900);
        evt('filterUndo', {'from': before, 'to': after});
      } else {
        applied += rest.length;
        evt('filterBulk', {'from': before, 'to': after, 'added': rest.length});
      }
    }
    evt('filtersDone', {'count': applied, 'from': startCount, 'n': remaining()});
    await hold(2600);

    // ---------------- ⑤ 추출 개수 → 번호 추출 → 보내기 ----------------
    // 추출 개수: 10·15·20·25 중 하나 (2026-12-13 사용자 지정). 촬영 모드는 광고가 꺼져 있어
    // 무료 한도(10)를 넘어도 보상형 광고 제안 없이 그대로 추출됩니다.
    const extractChoices = [10, 15, 20, 25];
    final extractN = extractChoices[rng.nextInt(extractChoices.length)];
    evt('step', {'i': 5});
    await hold(2700);
    final countField = find.byWidgetPredicate(
      (w) => w is TextField && w.decoration?.hintText == t.countHint,
    );
    await tap(countField, 'countField');
    // 실제 기기에서는 enterText 가 키보드 입력으로 들어가지 않아 입력칸 값을 직접 넣습니다.
    final ctl = tester.widget<TextField>(countField.first).controller!;
    ctl.text = '$extractN';
    await hold(600);
    FocusManager.instance.primaryFocus?.unfocus();
    await hold(600);
    await tap(find.text(t.extractButton), 'extract');
    final shareBtn = find.widgetWithText(ElevatedButton, t.shareButton);
    await waitFor(shareBtn, seconds: 60);
    await hold(700);
    evt('result', {'n': extractN});
    await hold(3600);
    await tap(shareBtn, 'share');
    evt('share'); // PC 프로그램이 3초 뒤 '뒤로' 키를 보내 공유 창을 닫습니다.
    await hold(5600);
    evt('end');
    await hold(1500);
  }, timeout: const Timeout(Duration(minutes: 12)));
}
