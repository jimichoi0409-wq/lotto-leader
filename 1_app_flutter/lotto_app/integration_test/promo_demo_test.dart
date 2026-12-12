// 홍보 쇼츠 촬영용 자동 시연 (앱 출시 빌드에는 포함되지 않습니다)
//
// 6_promo_video/make_shorts.py 가 에뮬레이터에서 이 시연을 실행하면서 화면을 녹화합니다.
// 시연 중 단계마다 "PROMO_EVT {...}" 를 로그로 남기고, PC 프로그램은 그 시각에 맞춰
// 자막·터치 표시를 영상에 넣습니다. 시각은 기기 시계(ms) 기준입니다.
//
// 직접 실행 (보통은 make_shorts.py 가 대신 실행):
//   flutter drive --profile --driver=test_driver/integration_test.dart
//     --target=integration_test/promo_demo_test.dart
//     --dart-define=PROMO_LANG=ko --dart-define=SCREENSHOT_MODE=true

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show rootBundle;
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:lotto_app/l10n/app_localizations.dart';
import 'package:lotto_app/main.dart' as app;
import 'package:shared_preferences/shared_preferences.dart';

const String lang = String.fromEnvironment('PROMO_LANG', defaultValue: 'ko');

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

/// 제외·포함 시연에 쓰는 번호 (모든 복권의 번호 범위 안)
const List<int> excludeNums = [4, 19, 33];
const int includeNum = 7;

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

    // 깨끗한 상태로 시작: 언어·가입·복권만 정해 둡니다 (에뮬레이터 전용)
    final prefs = await SharedPreferences.getInstance();
    await prefs.clear();
    await prefs.setString('languageCode', lang);
    await prefs.setString(
      'userProfile',
      jsonEncode({
        'nickname': 'Demo',
        'createdAt': DateTime.now().toIso8601String(),
      }),
    );
    await prefs.setString('gameId', localGame[lang]!);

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
    Future<int> settle({int minMs = 1400}) async {
      await hold(minMs);
      final end = DateTime.now().add(const Duration(seconds: 40));
      var last = remaining();
      while (DateTime.now().isBefore(end)) {
        await hold(400);
        final busy = find.byType(CircularProgressIndicator).evaluate().isNotEmpty;
        final now = remaining();
        if (!busy && now == last && now >= 0) break;
        last = now;
      }
      await hold(500);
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

    Future<void> scrollTo(Finder f, {double alignment = 0.0}) async {
      await Scrollable.ensureVisible(
        tester.element(f.first),
        alignment: alignment,
        duration: const Duration(milliseconds: 900),
        curve: Curves.easeInOutCubic,
      );
      await hold(250);
    }

    /// 화면에 보이는 첫 번째 "적용" 버튼 (스크롤 영역 안의 버튼만)
    Finder applyButton({required bool pattern}) {
      final all = find.widgetWithText(ElevatedButton, t.apply);
      return pattern ? all.last : all.first;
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
    });
    evt('ready'); // PC 프로그램이 이 신호를 보고 녹화를 시작합니다.
    await hold(3500);

    // 1) 첫 화면: 전체 조합 수
    var count = remaining();
    evt('hook', {'n': count});
    await hold(4200);

    // 2) 8개 언어
    await tap(find.byIcon(Icons.language_rounded), 'lang');
    evt('lang');
    await hold(3000);
    await tapBarrier();

    // 3) 8개 국가 11개 복권
    await tap(find.byIcon(Icons.arrow_drop_down_rounded), 'games');
    evt('games');
    await hold(1600);
    // 목록을 천천히 내려 11개 복권을 보여 준 뒤, 그 나라 복권을 이름으로 찾아 누릅니다.
    final games = jsonDecode(await rootBundle.loadString('assets/games/games.json'));
    final list = (games is List ? games : games['games']) as List;
    final g = list.firstWhere((x) => x['id'] == localGame[lang]);
    final gameName = (g['name'][lang] ?? g['name']['en']) as String;
    final sheetList = find.descendant(
      of: find.byType(BottomSheet),
      matching: find.byType(Scrollable),
    );
    final pos = tester.state<ScrollableState>(sheetList.first).position;
    await pos.animateTo(
      pos.maxScrollExtent,
      duration: const Duration(milliseconds: 1800),
      curve: Curves.easeInOut,
    );
    await hold(500);
    final idx = gameOrder.indexOf(localGame[lang]!);
    await pos.animateTo(
      pos.maxScrollExtent * idx / (gameOrder.length - 1),
      duration: const Duration(milliseconds: 1400),
      curve: Curves.easeInOut,
    );
    await hold(300);
    final tile = find.ancestor(
      of: find.descendant(of: find.byType(BottomSheet), matching: find.text(gameName)),
      matching: find.byType(ListTile),
    );
    await waitFor(tile, seconds: 5);
    await scrollTo(tile, alignment: 0.5);
    await hold(500);
    await tap(tile, 'pickGame');
    count = await settle();
    evt('gamePicked', {'n': count});
    await hold(1000);

    // 4) 최근 20회 많이·적게 나온 번호
    final recentField = find.byType(TextField).at(1);
    await tap(recentField, 'freqField');
    // 실제 기기에서는 enterText 가 키보드 입력으로 들어가지 않아 입력칸 값을 직접 넣습니다.
    final recentCtl = tester.widget<TextField>(recentField).controller!;
    recentCtl.text = '2';
    await hold(250);
    recentCtl.text = '20';
    FocusManager.instance.primaryFocus?.unfocus();
    await hold(600);
    await tap(find.widgetWithText(ElevatedButton, t.lookup), 'freq');
    evt('freq');
    await hold(4300);

    // 5) 패턴 필터: 하나씩 켤 때마다 남은 조합 수가 줄어듭니다.
    final checkboxes = find.byType(Checkbox);
    await scrollTo(checkboxes.first, alignment: 0.0);
    evt('filters', {'n': remaining()});
    await hold(2600);

    String titleOf(Finder box) {
      // 체크박스와 같은 줄의 제목 (도움말 아이콘 자리 문자는 뺌)
      final row = find.ancestor(of: box, matching: find.byType(Row)).first;
      final rich = find.descendant(of: row, matching: find.byType(RichText));
      for (final e in rich.evaluate()) {
        final text = (e.widget as RichText).text.toPlainText().replaceAll('\uFFFC', '').trim();
        if (text.length > 2) return text;
      }
      return '';
    }

    Finder boxForTitle(String title) {
      final rich = find.byWidgetPredicate(
        (w) => w is RichText && w.text.toPlainText().trim().startsWith(title),
      );
      final row = find.ancestor(of: rich, matching: find.byType(Row)).first;
      return find.descendant(of: row, matching: find.byType(Checkbox)).first;
    }

    // 첫 줄(역대 당첨 조합 제외)과 모든 복권에 있는 패턴 필터 3개를 하나씩 켭니다.
    // 체크박스가 아래쪽 메뉴에 가리지 않게 먼저 보이는 곳으로 올리고,
    // 켠 뒤에는 필터 머리글로 돌아가 "적용"을 누릅니다.
    final targets = <Finder>[
      checkboxes.at(1),
      boxForTitle(t.f3Consec),
      boxForTitle(t.f2Pairs),
      boxForTitle(t.fSkip1),
    ];
    var shown = 0;
    for (final box in targets) {
      if (box.evaluate().isEmpty) continue;
      final before = remaining();
      await scrollTo(box, alignment: 0.3);
      final title = titleOf(box);
      await tap(box, 'check');
      await hold(600);
      await scrollTo(checkboxes.first, alignment: 0.0);
      await tap(applyButton(pattern: true), 'apply');
      final after = await settle();
      shown++;
      evt('filter', {'i': shown, 'title': title, 'from': before, 'to': after});
      await hold(1900);
    }

    // 6) 제외할 번호 3개
    final excRow = find.text(t.excludeRow);
    await scrollTo(excRow, alignment: 0.35);
    {
      final before = remaining();
      await tap(excRow, 'excludeRow');
      evt('exclude');
      await hold(1300);
      for (final n in excludeNums) {
        final cell = find.descendant(of: find.byType(GridView), matching: find.text('$n'));
        await tap(cell, 'num');
        await hold(650);
      }
      await hold(900);
      await tapBarrier();
      await tap(applyButton(pattern: false), 'apply');
      final after = await settle();
      evt('excludeDone', {'from': before, 'to': after, 'nums': excludeNums});
      await hold(1900);
    }

    // 7) 꼭 넣을 번호 1개 (남는 조합이 넉넉할 때만)
    if (remaining() > 300) {
      final before = remaining();
      await tap(find.text(t.includeRow), 'includeRow');
      evt('include');
      await hold(1300);
      final cell = find.descendant(of: find.byType(GridView), matching: find.text('$includeNum'));
      await tap(cell, 'num');
      await hold(1100);
      await tapBarrier();
      await tap(applyButton(pattern: false), 'apply');
      final after = await settle();
      evt('includeDone', {'from': before, 'to': after, 'nums': [includeNum]});
      await hold(1900);
    }

    // 8) 번호 추출
    evt('extractReady', {'n': remaining()});
    await hold(1500);
    await tap(find.text(t.extractButton), 'extract');
    await waitFor(find.byType(app.CountUpNumber)); // 화면 유지 확인용
    await hold(900);
    evt('result');
    await hold(5500);
    await tapBarrier();

    // 9) 추출 기록
    await tap(find.text(t.menuHistory), 'history');
    evt('history');
    await hold(3000);
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await hold(1200);

    // 10) 당첨 결과 보기
    await tap(find.text(t.menuResults), 'winners');
    evt('winners');
    await hold(3300);
    await tapBarrier();
    await hold(600);

    evt('end');
    await hold(1500);
  }, timeout: const Timeout(Duration(minutes: 8)));
}
