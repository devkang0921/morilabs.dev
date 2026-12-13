<?php
// Native PHP functions and actual endpoint bodies; mutations only hit an in-memory wrapper.
$retentionNodes=['fixture://review'=>['mode'=>0040700]];
for ($index=0;$index<25;$index++) {
    $id='retained_'.$index; $path='fixture://review/'.$id;
    $retentionNodes[$path]=['mode'=>0040700];
    $retentionNodes[$path.'/preview.mp4']=['mode'=>0100600,'data'=>'video'];
    $retentionNodes[$path.'/review.json']=['mode'=>0100600,'data'=>json_encode([
        'id'=>$id,'title'=>'retention fixture','completedAt'=>gmdate('Y-m-d\TH:i:s\Z',time()-864000-$index),'expiresAt'=>null])];
}
$code=$sources['admin-auth.php'].substr($library,5).substr($sources['_memory_fs.php'],5)
    .'$testLogin=true;$testExpired=false;'.$memorySession
    .'AdminMemoryFiles::$nodes='.var_export($retentionNodes,true).';'
    .'$_SERVER=["REQUEST_METHOD"=>"GET"];$_GET=["action"=>"list"];'.substr($endpoint,5);
[$exit,$out,$err]=subprocess($code);
$retained=json_decode(explode('|STATUS=',$out)[0],true);
check($exit===0 && $err==='' && count($retained['items'])===20,'actual review list max20');
check($retained['items'][0]['id']==='retained_0' && $retained['items'][19]['id']==='retained_19','newest20 old videos retained without seven-day expiry');
$fields = ['title'=>'말씀', 'endingTexts'=>['첫째','둘째'], 'backgroundId'=>'sky','step'=>2,'sourceType'=>'upload'];
foreach (['한 줄'=>'한 줄', ''=>'', "첫째\n둘째"=>"첫째\n둘째", "첫째\r\n\r\n둘째"=>"첫째\n\n둘째", "첫째\r둘째"=>"첫째\n둘째"] as $title=>$expected) {
    check(shorts_draft_fields(array_merge($fields,['title'=>$title]))['title'] === $expected, 'intro title multiline normalization');
}
foreach ([null, [], "제목\t본문", "제목\x00본문", str_repeat('가',101)] as $title) {
    check(shorts_draft_fields(array_merge($fields,['title'=>$title])) === null, 'intro invalid title remains rejected');
}
$explicitBodyTitle = "[너는복이될지라]\n5.영적 알츠하이머";
foreach ([$explicitBodyTitle, str_replace("\n", "\r\n", $explicitBodyTitle)] as $title) {
    check(shorts_draft_fields(array_merge($fields, ['title'=>$title]))['title'] === $explicitBodyTitle,
        'explicit two-line body title persists through LF and CRLF drafts');
}
$decomposedBodyTitle = "[너는복이될지라]\n5.영적 알츠하이머";
check(shorts_draft_fields(array_merge($fields, ['title'=>$decomposedBodyTitle]))['title'] === $decomposedBodyTitle,
    'NFD title and explicit newline remain intact in saved source');
check(shorts_draft_fields($fields)['autoUploadYoutube'] === false, 'upload defaults off');
check(shorts_draft_fields($fields)['bodyTitleFontSize'] === null && shorts_draft_fields($fields)['bodyCaptionFontSize'] === 78, 'legacy body font defaults preserve automatic title and caption 78');
foreach (['bodyTitleFontSize'=>[24,180], 'bodyCaptionFontSize'=>[32,120]] as $key => [$minimum,$maximum]) {
    foreach ([$minimum,$maximum,(string)$minimum] as $value) {
        check(shorts_draft_fields(array_merge($fields,[$key=>$value]))[$key] === (int)$value, 'body font valid boundary '.$key);
    }
    foreach ([$minimum-1,$maximum+1,[],false,'oops','78.5'] as $value) {
        check(shorts_draft_fields(array_merge($fields,[$key=>$value])) === null, 'body font invalid input '.$key);
    }
}
check(shorts_draft_fields(array_merge($fields,['bodyTitleFontSize'=>'']))['bodyTitleFontSize'] === null, 'blank title size restores automatic fitting');

check(shorts_draft_fields(array_merge($fields,['autoUploadYoutube'=>'true']))['autoUploadYoutube'] === true, 'upload boolean persists');
foreach (['yes',1,[],null] as $badUpload) {
    if ($badUpload !== null) check(shorts_draft_fields(array_merge($fields,['autoUploadYoutube'=>$badUpload])) === null, 'invalid upload flag');
}
check(shorts_draft_fields($fields)['introChurchName'] === '라이트하우스 순천 더교회', 'missing church header uses exact new default');
foreach (['', '새 교회', str_repeat('가',30)] as $church) {
    check(shorts_draft_fields(array_merge($fields,['introChurchName'=>$church]))['introChurchName'] === $church, 'church header round trip');
}
foreach ([null, false, [], "교회\n이름", str_repeat('가',31)] as $church) {
    check(shorts_draft_fields(array_merge($fields,['introChurchName'=>$church])) === null, 'invalid church header');
}
check(shorts_draft_fields($fields)['sourcePublishedDate'] === '', 'legacy missing published date is empty');
foreach (['', '2024-02-29', '2026-07-02', '0001-01-01', '9999-12-31'] as $date) {
    check(shorts_draft_fields(array_merge($fields, ['sourcePublishedDate'=>$date]))['sourcePublishedDate'] === $date, 'valid calendar date');
}
foreach ([null, false, 20260702, [], '2025-02-29', '2024-02-30', '2026-04-31', '0000-01-01',
    '2026-00-01', '2026-13-01', '2026-01-00', '2026-7-02', '2026-07-2', ' 2026-07-02', "2026-07-02\n", '2026-07-02T00:00:00Z'] as $date) {
    check(shorts_draft_fields(array_merge($fields, ['sourcePublishedDate'=>$date])) === null, 'invalid calendar date');
}
check(shorts_draft_fields($fields)['endingTexts'] === ['첫째','둘째'], 'ordered slides');
check(!array_key_exists('endingTitles', shorts_draft_fields($fields)), 'legacy snapshot does not invent ending titles');
$separatedEndings = array_merge($fields, ['endingTexts'=>['', "본문\n\n보존"], 'endingTitles'=>['제목만', '']]);
check(shorts_draft_fields($separatedEndings)['endingTitles'] === ['제목만', ''], 'title-only and explicit empty heading persist');
check(shorts_draft_fields($separatedEndings)['endingTexts'] === ['', "본문\n\n보존"], 'explicit bodies never split');
check(shorts_draft_fields(array_merge($fields, ['endingTitles'=>'["첫 제목", ""]']))['endingTitles'] === ['첫 제목',''], 'multipart ending title list');
check(shorts_draft_fields(array_merge($fields, ['endingTitles'=>[str_repeat('😀',100), "여러\n줄"]])) !== null, 'Unicode heading boundary and newlines');
foreach ([null, false, 5, '{}', '{"0":"a","1":"b"}', [], ['one'], ['one','two','three'], [null,''], [5,''], [[], ''], [str_repeat('😀',101),''], ["제목\t",'']] as $badTitles) {
    check(shorts_draft_fields(array_merge($fields, ['endingTitles'=>$badTitles])) === null, 'invalid aligned title list');
}
foreach (["제목\n\n본문"=>['title'=>'제목','body'=>'본문'],
    "제목\r\n\r\n본문"=>['title'=>'제목','body'=>'본문'],
    "제목\n본문"=>['title'=>'','body'=>"제목\n본문"],
    "첫줄\n둘째줄\n\n본문"=>['title'=>'','body'=>"첫줄\n둘째줄\n\n본문"],
    "\n\n본문"=>['title'=>'','body'=>"\n\n본문"],
    "제목\n\n첫문단\n\n둘째문단"=>['title'=>'제목','body'=>"첫문단\n\n둘째문단"]] as $legacy=>$expected) {
    check(shorts_ending_parts($legacy) === $expected, 'legacy splits first blank line only with single heading');
}
check(shorts_draft_fields($fields)['storyboardOrder'] === ['body','ending-0','ending-1'], 'legacy canonical order');
check(shorts_draft_fields(array_merge($fields, ['introEnabled'=>true]))['storyboardOrder'] === ['intro','body','ending-0','ending-1'], 'intro canonical order');
$order = ['ending-1','body','ending-0','intro'];
check(shorts_draft_fields(array_merge($fields, ['introEnabled'=>true,'storyboardOrder'=>json_encode($order)]))['storyboardOrder'] === $order, 'multipart arbitrary order');
foreach ([null, false, 42, '{}', '{"0":"body"}', 'bad', [], ['body'],
    ['body','ending-0','ending-0'], ['intro','ending-0','ending-1'],
    ['body','ending-0','ending-2'], ['body','ending-0',1], ['body','ending-0','ending-01'],
    ['body','body','ending-1'], ['body','ending-0','ending-1','intro']] as $bad) {
    check(shorts_draft_fields(array_merge($fields, ['storyboardOrder'=>$bad])) === null, 'invalid storyboard order');
}
check(shorts_draft_fields(array_merge($fields, ['introEnabled'=>true,'storyboardOrder'=>['body','ending-0','ending-1']])) === null, 'enabled intro required');
check(shorts_draft_fields(array_merge($fields, ['endingTexts'=>['','last'],'storyboardOrder'=>['ending-1','body','ending-0']]))['storyboardOrder'] === ['ending-1','body','ending-0'], 'blank raw ending included');
check(shorts_draft_fields(array_merge($fields, ['endingTexts'=>[],'storyboardOrder'=>['body']])) !== null, 'body only valid');
check(shorts_draft_fields($fields)['introEnabled'] === false, 'legacy missing intro off');
check(shorts_draft_fields($fields)['fontId'] === 'nanum-gothic', 'default font');
check(shorts_draft_fields($fields)['endingBackgroundIds'] === [null,null], 'default inherited backgrounds');
$defaults = shorts_draft_fields($fields);
check($defaults['introFontId'] === null && $defaults['introBackgroundId'] === null && $defaults['introFontSize'] === 90, 'legacy intro style defaults');
check($defaults['endingFontIds'] === [null,null] && $defaults['endingFontSizes'] === [76,76], 'new unspecified ending size defaults');
check(shorts_draft_fields(array_merge($fields, ['endingFontSizes'=>[65,54]]))['endingFontSizes'] === [65,54], 'saved ending sizes unchanged');
check($defaults['endingTextAlign'] === 'center', 'legacy missing alignment stays centered');
check(shorts_draft_fields(array_merge($fields, ['endingTextAlign'=>'left']))['endingTextAlign'] === 'left', 'left alignment persists');
check(shorts_draft_fields(array_merge($fields, ['endingTextAlign'=>'invalid'])) === null, 'invalid alignment rejected');
$styled = shorts_draft_fields(array_merge($fields, ['introFontId'=>'nanum-myeongjo', 'introFontSize'=>'200',
    'introBackgroundId'=>'forest', 'endingFontIds'=>'[null,"nanum-square-round"]', 'endingFontSizes'=>'[null,32]']));
check($styled['introFontSize'] === 200 && $styled['endingFontSizes'] === [null,32], 'valid scalar multipart and nullable array sizes');
check($styled['endingFontIds'] === [null,'nanum-square-round'], 'per ending font alignment');
foreach (['introFontId','introBackgroundId'] as $key) {
    foreach ([false, 42, [], '../invalid'] as $bad) check(shorts_draft_fields(array_merge($fields, [$key=>$bad])) === null, 'invalid intro style ID');
}
foreach ([null, false, [], 31, 201, 54.5, '54.0', '1e2'] as $bad) {
    check(shorts_draft_fields(array_merge($fields, ['introFontSize'=>$bad])) === null, 'invalid intro size');
}
foreach (['endingFontIds','endingFontSizes'] as $key) {
    foreach ([null, [], [null], [null,null,null], '{}', '[false,null]', '["54",null]'] as $bad) {
        check(shorts_draft_fields(array_merge($fields, [$key=>$bad])) === null, 'invalid aligned style array');
    }
}
foreach ([31,121,54.5,false] as $bad) check(shorts_draft_fields(array_merge($fields, ['endingFontSizes'=>[$bad,null]])) === null, 'invalid ending size');

foreach (['nanum-gothic','nanum-myeongjo','nanum-square-round','nanum-barun-gothic','nanum-square','nanum-gothic-coding'] as $font) {
    $result = shorts_draft_fields(array_merge($fields, [
        'fontId'=>$font, 'introFontId'=>$font, 'endingFontIds'=>json_encode([null,$font])
    ]));
    check($result['fontId'] === $font && $result['introFontId'] === $font
        && $result['endingFontIds'] === [null,$font], 'font enum in all scopes');
}
check($defaults['introDurationSeconds'] === 2.0 && $defaults['endingDurationSeconds'] === 5.0, 'readable no-transition defaults');
foreach (['none','fade','slideleft','slideright','slideup','slidedown','wipeleft','wiperight'] as $effect) {
    $timed = shorts_draft_fields(array_merge($fields, ['transitionEffect'=>$effect]));
    check($timed['introDurationSeconds'] === ($effect === 'none' ? 2.0 : 2.8)
        && $timed['endingDurationSeconds'] === 5.0, 'ending default is five seconds regardless of transition');
    foreach ([0.8, 3.5, 4.0, 4.8, 5.0, 15.0] as $duration) {
        $custom = shorts_draft_fields(array_merge($fields, ['transitionEffect'=>$effect,
            'introDurationSeconds'=>$duration, 'endingDurationSeconds'=>$duration, 'endingDurations'=>[$duration,null]]));
        check($custom['introDurationSeconds'] === $duration && $custom['endingDurationSeconds'] === $duration
            && $custom['endingDurations'] === [$duration,null], 'saved durations retained including legacy minimum');
    }
}
$overridden = shorts_draft_fields(array_merge($fields, ['transitionEffect'=>'fade', 'introTransition'=>'none',
    'endingTransitions'=>['none',null]]));
check($overridden['introDurationSeconds'] === 2.0 && $overridden['endingDurations'] === [5.0,null], 'missing ending override is five seconds');
$overridden = shorts_draft_fields(array_merge($fields, ['introTransition'=>'fade']));
check($overridden['introDurationSeconds'] === 2.8, 'intro override determines default');
$nullableTiming = shorts_draft_fields(array_merge($fields, ['introDurationSeconds'=>null,
    'endingDurationSeconds'=>null, 'transitionEffect'=>'fade', 'endingTransitions'=>['none',null]]));
check($nullableTiming['introDurationSeconds'] === 2.8 && $nullableTiming['endingDurationSeconds'] === 5.0
    && $nullableTiming['endingDurations'] === [5.0,null], 'null durations use five second ending defaults');
foreach (['', false, [], 0.7, 15.1, INF, NAN, 'invalid'] as $bad) {
    foreach (['introDurationSeconds','endingDurationSeconds'] as $key) {
        check(shorts_draft_fields(array_merge($fields, [$key=>$bad])) === null, 'invalid duration rejected');
    }
}

check($defaults['transitionEffect'] === 'none' && $defaults['introTransition'] === null
    && $defaults['endingTransitions'] === [null,null], 'missing transition inheritance');
foreach (['none','fade','slideleft','slideright','slideup','slidedown','wipeleft','wiperight'] as $effect) {
    $result = shorts_draft_fields(array_merge($fields, [
        'transitionEffect'=>$effect, 'introTransition'=>$effect, 'endingTransitions'=>json_encode([null,$effect])
    ]));
    check($result['transitionEffect'] === $effect && $result['introTransition'] === $effect
        && $result['endingTransitions'] === [null,$effect], 'transition enum in all scopes');
}
foreach (['unknown','SLIDEUP',false,42,[]] as $bad) {
    foreach (['transitionEffect','introTransition'] as $key) {
        check(shorts_draft_fields(array_merge($fields, [$key=>$bad])) === null, 'invalid transition scalar');
    }
    check(shorts_draft_fields(array_merge($fields, ['endingTransitions'=>[null,$bad]])) === null, 'invalid ending transition');
    check(shorts_draft_fields(array_merge($fields, ['endingFontIds'=>[null,$bad]])) === null, 'invalid ending font');
}
check(shorts_draft_fields(array_merge($fields, ['transitionEffect'=>null])) === null, 'null common transition invalid');
check(shorts_draft_fields(array_merge($fields, ['introTransition'=>'', 'introFontId'=>'']))['introTransition'] === null,
    'empty multipart card options inherit');
foreach ([null, [], '', '../font.ttf', 'Arial'] as $font) {
    check(shorts_draft_fields(array_merge($fields,['fontId'=>$font])) === null, 'reject invalid font');
}
foreach ([null, [], [null], ['sky',null,null], ['../sky',null], [false,null], '{"x":"sky"}'] as $ids) {
    check(shorts_draft_fields(array_merge($fields,['endingBackgroundIds'=>$ids])) === null, 'reject invalid slide backgrounds');
}
check(shorts_draft_fields(array_merge($fields, ['endingTexts'=>[], 'endingBackgroundIds'=>'{}'])) === null,
    'empty JSON object is not a background list');
$aligned = shorts_draft_fields(array_merge($fields, ['endingTexts'=>['first','  ','last'],
    'endingBackgroundIds'=>'[null,"sky","forest"]']));
check($aligned['endingTexts'] === ['first','','last'], 'blank raw text retained');
check($aligned['endingBackgroundIds'] === [null,'sky','forest'], 'blank background alignment retained');
foreach ([true, false, 'true', 'false'] as $value) {
    check(shorts_draft_fields(array_merge($fields, ['introEnabled'=>$value]))['introEnabled'] === ($value === true || $value === 'true'), 'intro boolean normalization');
}
foreach ([null, 0, 1, '1', '', 'yes', [], ['true']] as $value) {
    check(shorts_draft_fields(array_merge($fields, ['introEnabled'=>$value])) === null, 'invalid intro boolean');
}
foreach (SHORTS_BACKGROUNDS as $background) {
    check(shorts_draft_fields(array_merge($fields, ['backgroundId'=>$background]))['backgroundId'] === $background, 'allowed background');
}
foreach ([['title'=>[]],['title'=>str_repeat('한',101)],['title'=>"bad\0"],['endingTexts'=>null],
    ['endingTexts'=>array_fill(0,11,'x')],['endingTexts'=>[str_repeat('한',301)]],['backgroundId'=>'../sky'],
    ['backgroundId'=>null],['step'=>5],['sourceType'=>'file'],['youtubeUrl'=>'https://evil.test/x','sourceType'=>'youtube']] as $bad) {
    check(shorts_draft_fields(array_merge($fields,$bad)) === null, 'invalid draft '.json_encode($bad));
}
$canonical='https://www.youtube.com/watch?v=abcdefghijk';
foreach ([$canonical,'https://youtu.be/abcdefghijk?t=2','https://youtube.com/shorts/abcdefghijk'] as $url) check(shorts_youtube_url($url)===$canonical,'YouTube canonical');
foreach ([null,[], 'file:///etc/passwd','https://evil.test/watch?v=abcdefghijk',
    'https://youtube.com.evil.test/watch?v=abcdefghijk','https://youtube.com@evil.test/watch?v=abcdefghijk',
    'https://www.youtube.com:443/watch?v=abcdefghijk','https://youtube.com/playlist?list=abc',
    $canonical.'&list=abc','https://youtube.com/watch?v[]=abcdefghijk','https://youtu.be/../../etc/passwd'] as $url) {
    check(shorts_youtube_url($url)===null,'unsafe source URL');
}
$track=['id'=>'cc0-calm-fixture','label'=>'Calm fixture','license'=>'CC0-1.0','attributionRequired'=>false,
    'licenseUrl'=>'https://creativecommons.org/publicdomain/zero/1.0/'];
$catalog=shorts_music_catalog([$track,array_merge($track,['id'=>'../track']),array_merge($track,['id'=>'cc0-invalid-fixture','licenseUrl'=>'javascript:alert(1)'])]);
check(count($catalog)===2,'safe licensed catalog only plus none');
check(count(shorts_music_catalog([array_merge($track,['license'=>'CC-BY-4.0']), array_merge($track,['attributionRequired'=>true]), array_merge($track,['id'=>'inc-usuan1100626']), array_diff_key($track,['license'=>true])]))===1,'reject attribution-required and missing license metadata');
check(shorts_selection(['candidateId'=>'1','speed'=>'1','backgroundId'=>'sky','musicId'=>$track['id']],$catalog)!==null,'licensed track selectable');
$withCredit=$valid; $withCredit['musicAttribution']='Historical music credit';
check(shorts_metadata($withCredit,'job_123',$now)['musicAttribution']==='Historical music credit','historical completed attribution preserved');
$music=[['id'=>'none','label'=>'음악 없음']];
$selection=['candidateId'=>'2','speed'=>'1.1','backgroundId'=>'forest','musicId'=>'none',
    'removeSilence'=>true,'bodyPreviewRevision'=>str_repeat('b',32)];
check(shorts_selection($selection,$music)['speed']===1.1,'valid selection');
foreach (['1','1.1','1.2','1.3','1.4','1.5','1.6','1.7','1.8'] as $speed) {
    check(shorts_selection(array_merge($selection,['speed'=>$speed]),$music)['speed'] === (float)$speed, 'full supported speed range');
}
foreach ([null, false, [], '', 'NaN', 'INF', '0.9', '1.85', '1.9'] as $speed) check(shorts_speed($speed) === null, 'invalid speed rejected');
$cues = [['start'=>0,'end'=>2.5,'text'=>'교정 자막'],['start'=>2.5,'end'=>40,'text'=>'Second cue']];
check(shorts_captions($cues, 40) !== null && shorts_captions(json_encode($cues), 40) !== null, 'native and JSON captions');
check(shorts_captions([], 40) === [] && shorts_captions('[]', 40) === [], 'empty captions explicitly allowed');
$badCues = [null, '{}', 'null', 'bad json', ['cue'=>$cues[0]], [null], [['start'=>0,'end'=>1]],
    [['start'=>'0','end'=>1,'text'=>'x']], [['start'=>true,'end'=>1,'text'=>'x']],
    [['start'=>-1,'end'=>1,'text'=>'x']], [['start'=>0,'end'=>INF,'text'=>'x']],
    [['start'=>NAN,'end'=>1,'text'=>'x']], [['start'=>2,'end'=>2,'text'=>'x']],
    [['start'=>0,'end'=>41,'text'=>'x']], [['start'=>0,'end'=>1,'text'=>'  ']], [['start'=>0,'end'=>1,'text'=>"\u{00A0}"]],
    [['start'=>0,'end'=>1,'text'=>str_repeat('가',2001)]], array_reverse($cues),
    array_fill(0,513,['start'=>0,'end'=>1,'text'=>'x']), array_fill(0,51,['start'=>0,'end'=>1,'text'=>str_repeat('가',2000)])];
foreach ($badCues as $invalid) check(shorts_captions($invalid, 40) === null, 'invalid captions rejected');
foreach ([0, 1, '0', '12'] as $revision) check(shorts_captions_revision($revision) === (int)$revision, 'caption revision normalized');
foreach ([null, true, -1, 1.0, '01', '1.5', [], '1000000000'] as $revision) check(shorts_captions_revision($revision) === null, 'invalid revision rejected');
foreach ([['candidateId'=>'4'],['candidateId'=>2],['speed'=>'1.9'],['speed'=>[]],['musicId'=>'auto'],['backgroundId'=>'/etc/passwd']] as $bad) {
    check(shorts_selection(array_merge($selection,$bad),$music)===null,'invalid selection');
}
$multi=array_merge($selection,['candidateIds'=>['3','1','2']]);
check(shorts_selection($multi,$music)['candidateIds']===['1','2','3'],'all selections canonicalized');
check(shorts_selection(array_merge($multi,['candidateIds'=>'["1","3"]']),$music)['candidateIds']===['1','3'],'JSON form selection');
foreach ([[],null,'', '1,2', '{}', '[1,2]', ['1','1'], ['1','4'], [1], ['1','2','3','1'], ['x'=>'1']] as $ids) {
    check(shorts_selection(array_merge($selection,['candidateIds'=>$ids]),$music)===null,'invalid multi selection');
}
check(shorts_selection(array_diff_key($selection,['candidateId'=>true]),$music)===null,'missing selection');
$owner=shorts_owner(['admin_uid'=>'notice','admin_role'=>'full']);
check($owner===shorts_owner(['admin_uid'=>'other','admin_role'=>'full']),'full administrators share shorts workspace');
check($owner===shorts_owner(['admin_uid'=>'notice','admin_role'=>'shorts']),'church roles share shorts workspace');
check($owner!==shorts_owner([]),'anonymous never joins shared workspace');
check($owner!==shorts_owner(['admin_uid'=>'notice','admin_role'=>'unknown']),'unknown role never joins shared workspace');
$candidates=[];
foreach (['1','2','3'] as $index=>$id) $candidates[]=['id'=>$id,'startSeconds'=>$index*60,'durationSeconds'=>40,
    'previewFile'=>'preview-'.$id.'.mp4','musicId'=>'none','speed'=>1,'backgroundId'=>'sky'];
check(count(shorts_candidates($candidates))===3,'three real candidate descriptors');
foreach ([36, 51, 52, 119.5, 120, '120'] as $duration) {
    $longCandidates = $candidates;
    foreach ($longCandidates as &$candidate) {
        $candidate['durationSeconds'] = $duration;
        $candidate['captions'] = [['start'=>(float)$duration - 1,'end'=>(float)$duration,'text'=>'마지막 말씀']];
    }
    unset($candidate);
    $projected = shorts_candidates($longCandidates);
    check(count($projected) === 3 && $projected[2]['durationSeconds'] === (float)$duration,
        'source candidates retain complete 36 through 120 second durations');
    check($projected[2]['captions'][0]['end'] === (float)$duration, 'late source caption clock is not clipped to 51 seconds');
}
foreach ([null, false, true, [], '', 'NaN', 'INF', NAN, INF, -1, 0, 35.999, 120.001, 180] as $duration) {
    $invalidCandidates = $candidates;
    $invalidCandidates[0]['durationSeconds'] = $duration;
    check(shorts_candidates($invalidCandidates) === [], 'invalid or out-of-range candidate duration rejected');
}
$missingDuration = $candidates; unset($missingDuration[0]['durationSeconds']);
check(shorts_candidates($missingDuration) === [], 'missing candidate duration rejected');
foreach ([['오늘도 은혜 안에 걸어가세요.', '말씀을 이웃과 나누세요.'], ['하나', '둘', str_repeat('가',300)]] as $suggestions) {
    check(shorts_ending_suggestions($suggestions) === $suggestions, 'valid two or three Korean endings');
    $withEndings = $candidates; $withEndings[0]['endingSuggestions'] = $suggestions;
    $projected = shorts_candidates($withEndings);
    check($projected[0]['endingSuggestions'] === $suggestions && $projected[0]['endingSuggestionsState'] === 'ready'
        && $projected[0]['endingSuggestionsRetryable'] === false, 'list projection preserves validated optional endings');
}
foreach ([null, false, 'bad', [], ['하나'], ['하나','둘','셋','넷'], ['','둘'], ['English','둘'],
    [42,'둘'], ['a'=>'하나','b'=>'둘'], [str_repeat('가',301),'둘'], ["가\0",'둘'], ["\xff",'둘']] as $invalidEndings) {
    check(shorts_ending_suggestions($invalidEndings) === null, 'invalid optional suggestions discarded');
    $withEndings = $candidates; $withEndings[0]['endingSuggestions'] = $invalidEndings;
    $projected = shorts_candidates($withEndings);
    check(count($projected) === 3 && !isset($projected[0]['endingSuggestions'])
        && $projected[0]['endingSuggestionsState'] === 'missing', 'malformed suggestions do not hide usable legacy candidates');
}
$legacyEndings = shorts_candidates($candidates);
check(!isset($legacyEndings[0]['endingSuggestions']) && $legacyEndings[0]['endingSuggestionsRetryable'] === false,
    'legacy candidates without ending suggestions remain available');
$retryableEndings = $candidates; $retryableEndings[0]['endingSuggestionsRetryable'] = true;
check(shorts_candidates($retryableEndings)[0]['endingSuggestionsRetryable'] === true, 'optional retry state preserved');
foreach ([null,[],array_slice($candidates,0,2)] as $raw) check(shorts_candidates($raw)===[],'missing candidates');
$bad=$candidates; $bad[1]['startSeconds']=0;
check(shorts_candidates($bad)===[],'duplicate excerpt rejected');
$bad=$candidates; $bad[0]['previewFile']='../../secret';
check(shorts_candidates($bad)===[],'candidate path rejected');
$queueEndpoint=preg_replace('/^require __DIR__ .*;$/m','',$sources['shorts-queue.php']);
$queueLibrary=str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-queue'","'fixture://queue'",$sources['shorts-queue-lib.php']);
$queueLibrary .= substr(str_replace('SHORTS_ROOT', "'fixture://review'", $sources['shorts-projects-lib.php']), 5);
$queueLibrary .= substr($sources['shorts-preparation-lib.php'], 5);
$queueLibrary .= substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/youtube-oauth'", "'fixture://oauth'", $sources['shorts-youtube-lib.php']), 5);
$jobId=str_repeat('a',32);
$draftPath='fixture://queue/.drafts/'.$owner;
$migratedDraftPath=$draftPath.'/projects/'.substr(hash('sha256','legacy-project:'.$owner),0,32);
$draftFixture=array_merge($fields,['sourcePublishedDate'=>'2024-02-29','id'=>$jobId,'sourceUploaded'=>true,'sourceName'=>'sermon.mp4','selection'=>shorts_selection($selection,$music)]);
$queueNodes=[
    'fixture://queue'=>['mode'=>0040700],
    'fixture://queue/capabilities.json'=>['mode'=>0100600,'data'=>json_encode(['aiConfigured'=>true])],
    'fixture://queue/.drafts'=>['mode'=>0040700],
    $draftPath=>['mode'=>0040700],
    $draftPath.'/draft.json'=>['mode'=>0100600,'data'=>json_encode($draftFixture)],
    $draftPath.'/source'=>['mode'=>0100600,'data'=>'PRIVATE-SOURCE'],
    'fixture://queue/'.$jobId=>['mode'=>0040700],
    'fixture://queue/'.$jobId.'/request.json'=>['mode'=>0100600,'data'=>json_encode(['id'=>$jobId,'owner'=>$owner,'title'=>'private title','phase'=>'analyze'])],
    'fixture://queue/'.$jobId.'/status.json'=>['mode'=>0100600,'data'=>json_encode(['id'=>$jobId,'status'=>'awaiting_selection','stage'=>'ready','progress'=>null,'candidates'=>$candidates])],
];
foreach (['1','2','3'] as $id) $queueNodes['fixture://queue/'.$jobId.'/preview-'.$id.'.mp4']=['mode'=>0100600,'data'=>'0123456789'];
$previewDir='fixture://queue/'.$jobId.'/body-previews/'.str_repeat('b',32);
$queueNodes['fixture://queue/'.$jobId.'/body-previews']=['mode'=>0040700];
$queueNodes[$previewDir]=['mode'=>0040700];
$queueNodes[$previewDir.'/request.json']=['mode'=>0100600,'data'=>json_encode(array_merge($selection,['revision'=>str_repeat('b',32)]))];
$queueNodes[$previewDir.'/status.json']=['mode'=>0100600,'data'=>json_encode(['revision'=>str_repeat('b',32),'status'=>'completed'])];
$queueNodes[$previewDir.'/preview.mp4']=['mode'=>0100600,'data'=>'0123456789'];
$queueCases=[
    [false,'full','GET',[],[],null,401,null],
    [true,'full','GET',[],[],null,200,'"sourceUploaded":true'],
    [true,'full','GET',[],[],null,200,'"candidateIds":["2"]'],
    [true,'shorts','GET',[],[],null,200,'"currentJob":{'],
    [true,'shorts','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],null,200,'0123456789|STATUS'],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],null,200,'0123456789|STATUS'],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],'bytes=2-5',206,'2345|STATUS'],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],'bytes=-3',206,'789|STATUS'],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],'bytes=99-',416,null],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],'bytes=0-1,3-4',416,null],
    [true,'full','GET',['action'=>'preview','id'=>$jobId,'candidateId'=>'../source'],[],null,404,null],
    [true,'full','HEAD',['action'=>'preview','id'=>$jobId,'candidateId'=>'1'],[],null,200,'|STATUS=200'],
    [true,'full','POST',[],['action'=>'saveDraft'],null,403,null],
    [true,'full','POST',[],array_merge($fields,['action'=>'saveDraft','csrf'=>'abc']),null,200,'"sourceUploaded":true'],
    [true,'full','POST',[],array_merge($fields,['action'=>'saveDraft','introEnabled'=>'true','csrf'=>'abc']),null,200,'"introEnabled":true'],
    [true,'full','POST',[],array_merge($fields,['action'=>'saveDraft','introEnabled'=>'false','csrf'=>'abc']),null,200,'"introEnabled":false'],
    [true,'full','POST',[],array_merge($fields,['action'=>'saveDraft','introEnabled'=>'yes','csrf'=>'abc']),null,422,null],
    [true,'full','POST',[],array_merge($fields,['action'=>'saveDraft','title'=>[],'csrf'=>'abc']),null,422,null],
    [true,'full','POST',[],array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']),null,202,'"status":"queued"'],
    [true,'full','POST',[],array_merge($selection,['action'=>'finalize','id'=>$jobId,'musicId'=>'auto','csrf'=>'abc']),null,422,null],
    [true,'shorts','POST',[],array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']),null,202,'"status":"queued"'],
    [true,'full','POST',[],['action'=>'analyze','csrf'=>'abc'],null,200,'"id":"'.$jobId.'"'],
];
foreach (['["1"]','["1","3"]','["1","2","3"]','[]','["1","1"]','[1]','null'] as $ids) {
    $validIds=in_array($ids,['["1"]','["1","3"]','["1","2","3"]'],true);
    $queueCases[]=[true,'full','POST',[],array_merge($selection,['candidateIds'=>$ids,'action'=>'finalize','id'=>$jobId,'csrf'=>'abc']),null,$ids==='["1"]'?409:422,null];
    $queueCases[]=[true,'full','POST',[],array_merge($fields,$selection,['candidateIds'=>$ids,'action'=>'saveDraft','csrf'=>'abc']),null,($validIds || $ids==='[]')?200:422,null];
}
foreach (['removeSilence'=>false,'speed'=>'1.2','backgroundId'=>'sky','bodyPreviewRevision'=>str_repeat('c',32)] as $key=>$value) {
    $queueCases[]=[true,'full','POST',[],array_merge($selection,[$key=>$value,'action'=>'finalize','id'=>$jobId,'csrf'=>'abc']),null,409,null];
}
$queueCases[]=[true,'full','POST',[],array_merge(array_diff_key($selection,['bodyPreviewRevision'=>true]),['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']),null,409,null];
$queueCases[]=[true,'full','POST',[],array_merge($selection,['removeSilence'=>'yes','action'=>'bodyPreview','id'=>$jobId,'csrf'=>'abc']),null,422,null];
$queueCases[]=[true,'full','POST',[],['action'=>'bodyPreview','id'=>$jobId],null,403,null];
$queueCases[]=[true,'full','POST',[],array_merge($selection,['action'=>'bodyPreview','id'=>$jobId,'csrf'=>'abc']),null,202,'"status":"queued"'];
$queueCases[]=[true,'full','GET',['action'=>'finalPreview','id'=>$jobId],[],null,404,null];
$queueCases[]=[true,'shorts','GET',['action'=>'bodyPreviewStatus','id'=>$jobId,'revision'=>str_repeat('b',32)],[],null,200,'"status":"completed"'];
$queueCases[]=[true,'full','GET',['action'=>'bodyPreviewStatus','id'=>$jobId,'revision'=>'../x'],[],null,404,null];
$queueCases[]=[true,'full','GET',['action'=>'bodyPreviewStatus','id'=>$jobId,'revision'=>str_repeat('b',32)],[],null,200,'"status":"completed"'];
$queueCases[]=[true,'full','GET',['action'=>'bodyPreview','id'=>$jobId,'revision'=>str_repeat('b',32)],[],'bytes=2-5',206,'2345|STATUS'];
foreach ($queueCases as [$login,$role,$method,$get,$post,$range,$expectedStatus,$expected]) {
    $session=$role==='shorts'?str_replace('admin_role|s:4:"full";','admin_role|s:6:"shorts";',$memorySession):$memorySession;
    $server=['REQUEST_METHOD'=>$method]; if ($range!==null) $server['HTTP_RANGE']=$range;
    $code=$sources['admin-auth.php'].substr($sources['shorts-settings-lib.php'],5)
        .substr($sources['shorts-lib.php'],5).substr($queueLibrary,5).substr($sources['_memory_fs.php'],5)
        .'$testLogin='.var_export($login,true).';$testExpired=false;'.$session
        .'AdminMemoryFiles::$nodes='.var_export($queueNodes,true).';'
        .'$_SERVER='.var_export($server,true).';$_GET='.var_export($get,true).';$_POST='.var_export($post,true).';$_FILES=[];'
        .substr($queueEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='' && str_contains($out,'|STATUS='.$expectedStatus)
        && ($expected===null || str_contains($out,$expected)),
        'queue endpoint '.$method.' '.json_encode($get).' '.($post['action']??'').' status '.$expectedStatus.' '.$err.' '.$out);
    if ($role==='shorts' && $method==='GET' && !$get) check(str_contains($out,'sermon.mp4') && str_contains($out,'private title'),'both church roles see shared draft');
}
// New drafts default to URLs; explicit and pre-selector saved drafts retain their source.
foreach (['new'=>'youtube', 'upload'=>'upload', 'youtube'=>'youtube', 'legacy'=>'upload'] as $scenario=>$expectedSource) {
    $fixture=$queueNodes;
    if ($scenario==='new') unset($fixture[$draftPath.'/draft.json'], $fixture[$draftPath.'/source']);
    else {
        $snapshot=$draftFixture;
        if ($scenario==='legacy') unset($snapshot['sourceType']);
        else $snapshot['sourceType']=$scenario;
        $fixture[$draftPath.'/draft.json']['data']=json_encode($snapshot);
    }
    $code=$sources['admin-auth.php'].substr($sources['shorts-settings-lib.php'],5)
        .substr($sources['shorts-lib.php'],5).substr($queueLibrary,5).substr($sources['_memory_fs.php'],5)
        .'$testLogin=true;$testExpired=false;'.$memorySession
        .'AdminMemoryFiles::$nodes='.var_export($fixture,true).';'
        .'$_SERVER=["REQUEST_METHOD"=>"GET"];$_GET=[];$_POST=[];$_FILES=[];'
        .substr($queueEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    $response=json_decode(explode('|STATUS=', $out)[0], true);
    check($exit===0 && $err==='' && ($response['draft']['sourceType']??null)===$expectedSource,
        'source default/restoration '.$scenario.' '.$err.' '.$out);
    check(($response['draft']['introEnabled']??null) === ($scenario==='new'), 'new intro on / legacy intro off '.$scenario);
}
// Changing only the order invalidates the analyzed reference; omitted legacy order does not.
foreach ([['body','ending-0','ending-1'], ['ending-1','body','ending-0']] as $order) {
    $post=array_merge($fields, ['action'=>'saveDraft','csrf'=>'abc','storyboardOrder'=>json_encode($order)]);
    $code=$sources['admin-auth.php'].substr($sources['shorts-settings-lib.php'],5).substr($sources['shorts-lib.php'],5)
        .substr($queueLibrary,5).substr($sources['_memory_fs.php'],5).'$testLogin=true;$testExpired=false;'.$memorySession
        .'AdminMemoryFiles::$nodes='.var_export($queueNodes,true).';'
        .'$_SERVER=["REQUEST_METHOD"=>"POST"];$_POST='.var_export($post,true).';$_FILES=[];'.substr($queueEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    $saved=json_decode(explode('|STATUS=', $out)[0], true)['draft'] ?? [];
    check($exit===0 && $err==='' && ($saved['storyboardOrder']??null)===$order, 'order persisted');
    check(isset($saved['id']), 'design edits preserve analyzed candidates');
}
// New uploaded/YouTube analysis snapshots, missing AI, and immutable finalization.
foreach (['upload','youtube','missing-ai','selection-conflict','not-ready'] as $scenario) {
    $fixture=$queueNodes;
    $post=['action'=>'analyze','csrf'=>'abc']; $expectedStatus=202;
    $snapshot=$draftFixture; unset($snapshot['id'],$snapshot['selection']);
    $snapshot['sourceJobId']=$jobId;
    if ($scenario==='youtube') {
        $snapshot['sourceType']='youtube'; $snapshot['youtubeUrl']=$canonical; $snapshot['introEnabled']=true;
        $snapshot['sourcePublishedDate']='2026-07-02';
        $snapshot['introFontId']='nanum-myeongjo'; $snapshot['introFontSize']=110;
        $snapshot['introBackgroundId']='forest';
        $snapshot['storyboardOrder']=['ending-1','body','intro','ending-0'];
        $snapshot['endingFontIds']=array_fill(0,count($snapshot['endingTexts']), 'nanum-square-round');
        $snapshot['endingFontSizes']=array_fill(0,count($snapshot['endingTexts']), 72);
        unset($fixture[$draftPath.'/source']);
    }
    if ($scenario==='missing-ai') {
        unset($fixture['fixture://queue/capabilities.json']); $expectedStatus=503;
    }
    if (in_array($scenario,['selection-conflict','not-ready'],true)) {
        $snapshot=$draftFixture;
        $post=array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']); $expectedStatus=409;
        if ($scenario==='selection-conflict') {
            $existing=shorts_selection($selection,$music); $existing['candidateIds']=['1'];
            $fixture['fixture://queue/'.$jobId.'/selection.json']=['mode'=>0100600,'data'=>json_encode($existing)];
        } else unset($fixture['fixture://queue/'.$jobId.'/preview-3.mp4']);
    }
    $fixture[$draftPath.'/draft.json']['data']=json_encode($snapshot);
    $inspectCode='register_shutdown_function(function(){ foreach(AdminMemoryFiles::$nodes as $path=>$node) {'
        .'if (str_ends_with($path,"/request.json") && !str_contains($path,"'. $jobId .'")) echo "|REQUEST=".$node["data"]; }});';
    $code=$sources['admin-auth.php'].substr($sources['shorts-settings-lib.php'],5).substr($sources['shorts-lib.php'],5)
        .substr($queueLibrary,5).substr($sources['_memory_fs.php'],5).'$testLogin=true;$testExpired=false;'.$memorySession
        .'AdminMemoryFiles::$nodes='.var_export($fixture,true).';'.$inspectCode
        .'$_SERVER=["REQUEST_METHOD"=>"POST"];$_POST='.var_export($post,true).';$_FILES=[];'.substr($queueEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='' && str_contains($out,'|STATUS='.$expectedStatus),'new snapshot '.$scenario.' '.$err.' '.$out);
    if ($expectedStatus===202) {
        $request=json_decode(explode('|REQUEST=',$out)[1],true);
        check($request['sourcePublishedDate'] === ($snapshot['sourcePublishedDate'] ?? ''), 'published date propagated to analysis');
        check($request['phase']==='analyze' && $request['sourceType']===$scenario && $request['owner']===$owner,
            'owned immutable analysis request '.$scenario);
        check($request['storyboardOrder'] === ($scenario==='youtube' ? ['ending-1','body','intro','ending-0'] : ['body','ending-0','ending-1']), 'immutable storyboard order');
        check($request['introEnabled'] === ($scenario==='youtube'), 'intro immutable snapshot '.$scenario);
        check($request['introFontSize'] === ($scenario==='youtube' ? 110 : 90), 'immutable intro size');
        check($request['introFontId'] === ($scenario==='youtube' ? 'nanum-myeongjo' : null), 'immutable intro font');
        check($request['endingFontSizes'] === array_fill(0,count($snapshot['endingTexts']), $scenario==='youtube' ? 72 : 76), 'immutable ending sizes');
    }
}
// Inspect persisted state after real terminating save/finalize endpoint code executes.
foreach (['legacy'] as $selectionMode) {
if ($selectionMode==='multi') $selection=array_merge($selection,['candidateIds'=>['1','2','3']]);
foreach (['saveDraft','finalize'] as $action) {
    $post=$action==='saveDraft'?array_merge($fields,['title'=>'restored title','introEnabled'=>'true','action'=>$action,'csrf'=>'abc']):array_merge($selection,['action'=>$action,'id'=>$jobId,'csrf'=>'abc']);
    $inspect=$action==='saveDraft'?$draftPath.'/projects/'.substr(hash('sha256','legacy-project:'.$owner),0,32).'/draft.json':'fixture://queue/'.$jobId.'/selection.json';
    $code=$sources['admin-auth.php'].substr($sources['shorts-settings-lib.php'],5).substr($sources['shorts-lib.php'],5)
        .substr($queueLibrary,5).substr($sources['_memory_fs.php'],5).'$testLogin=true;$testExpired=false;'.$memorySession
        .'AdminMemoryFiles::$nodes='.var_export($queueNodes,true).';'
        .'register_shutdown_function(function(){echo "|SAVED=".file_get_contents('.var_export($inspect,true).');});'
        .'$_SERVER=["REQUEST_METHOD"=>"POST"];$_POST='.var_export($post,true).';$_FILES=[];'
        .substr($queueEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='' && str_contains($out,'|SAVED='),'atomic '.$action.' persists '.$err);
    $saved=json_decode(explode('|SAVED=',$out)[1],true);
    check($action==='saveDraft' ? ($saved['title']==='restored title' && $saved['introEnabled']===true && $saved['sourceUploaded']===true && $saved['sourceName']==='sermon.mp4')
        : (shorts_selection($saved,$music)===shorts_selection($selection,$music) && isset($saved['design']['endingTexts']) && $saved['design']['title']===$draftFixture['title'] && $saved['design']['sourcePublishedDate']===($draftFixture['sourcePublishedDate']??'')), 'refresh persistence / exact selection schema');
}

check(shorts_draft_fields($fields)['endingEnabled'] === true, 'legacy endings default on');
foreach ([true, false, 'true', 'false'] as $endingFlag) {
    $endingFields = shorts_draft_fields(array_merge($fields, ['endingEnabled'=>$endingFlag]));
    check($endingFields['endingEnabled'] === in_array($endingFlag, [true, 'true'], true), 'strict ending boolean normalization');
    check($endingFields['endingTexts'] === shorts_draft_fields($fields)['endingTexts']
        && $endingFields['storyboardOrder'] === shorts_draft_fields($fields)['storyboardOrder'], 'disabled endings preserve content and order');
}
foreach ([null, 0, 1, '', '0', '1', 'yes', [], new stdClass()] as $invalidEndingFlag) {
    check(shorts_draft_fields(array_merge($fields, ['endingEnabled'=>$invalidEndingFlag])) === null, 'invalid ending flag rejected');
}

// Queue lifecycle: real endpoint + in-memory persisted files, including retry replay.
$runLifecycle = function ($nodes, $post = [], $login = true, $role = 'full', $state = [], $get = []) use ($sources, $queueLibrary, $memorySession, $queueEndpoint) {
    $endpoint = str_replace('admin_start();', 'admin_start();$_SESSION=array_merge($_SESSION,'.var_export($state,true).');', $queueEndpoint);
    $session = $role === 'full' ? $memorySession : str_replace('admin_role|s:4:"full";', 'admin_role|s:'.strlen($role).':"'.$role.'";', $memorySession);
    $code = $sources['admin-auth.php'] . substr($sources['shorts-settings-lib.php'], 5)
        . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'fixture://review'", $sources['shorts-lib.php']), 5)
        . substr($queueLibrary, 5) . substr($sources['_memory_fs.php'], 5)
        . '$testLogin=' . var_export($login, true) . ';$testExpired=false;' . $session
        . 'AdminMemoryFiles::$nodes=' . var_export($nodes, true) . ';'
        . 'register_shutdown_function(function(){echo "|NODES=".json_encode(AdminMemoryFiles::$nodes)."|SESSION=".json_encode($_SESSION);});'
        . '$_SERVER=["REQUEST_METHOD"=>' . var_export($post ? 'POST' : 'GET', true) . '];$_GET=[];$_FILES=[];$_POST='
        . var_export($post, true) . ';$_GET='.var_export($get,true).';' . substr($endpoint, 5);
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '', 'lifecycle native execution ' . $err);
    return [$out, json_decode(explode('|SESSION=',explode('|NODES=', $out)[1])[0], true),
        json_decode(explode('|STATUS=', $out)[0], true), json_decode(explode('|SESSION=', $out)[1], true)];
};
$jobPath = 'fixture://queue/' . $jobId;
$captionPost = ['action'=>'saveCandidateCaptions','id'=>$jobId,'candidateId'=>'2','captions'=>json_encode($cues),'captionsRevision'=>'0','csrf'=>'abc'];
foreach ([
    [[], true, 'full', 200], [['csrf'=>'wrong'], true, 'full', 403], [[], false, 'full', 401], [[], true, 'shorts', 200],
    [['id'=>str_repeat('f',32)], true, 'full', 404], [['candidateId'=>'../source'], true, 'full', 422],
    [['captions'=>null], true, 'full', 422], [['captions'=>'{}'], true, 'full', 422],
    [['captions'=>json_encode([['start'=>0,'end'=>41,'text'=>'out of bounds']])], true, 'full', 422],
    [['captionsRevision'=>null], true, 'full', 422], [['captionsRevision'=>'1'], true, 'full', 409],
] as [$change,$login,$role,$expected]) {
    [$out,$nodes] = $runLifecycle($queueNodes,array_merge($captionPost,$change),$login,$role);
    check(str_contains($out,'|STATUS='.$expected),'caption save authentication/validation '.$expected.' '.$out);
    if ($expected !== 200) check(!isset($nodes[$jobPath.'/candidate-captions/2.json']),'invalid captions never written');
}
[$out,$captionNodes,$savedCaptions] = $runLifecycle($queueNodes,$captionPost);
check($savedCaptions['captionsRevision'] === 1 && $savedCaptions['captions'] == $cues,'normal caption save returns revision');
check(($captionNodes[$jobPath.'/candidate-captions']['mode'] & 0777) === 0700
    && ($captionNodes[$jobPath.'/candidate-captions/2.json']['mode'] & 0777) === 0600,'captions remain private');
[$out,$unchanged] = $runLifecycle($captionNodes,$captionPost);
check(str_contains($out,'|STATUS=409') && $unchanged[$jobPath.'/candidate-captions/2.json'] === $captionNodes[$jobPath.'/candidate-captions/2.json'],'stale concurrent tab cannot overwrite');
foreach ([['mode'=>0120777,'data'=>'outside'], ['mode'=>0100600,'data'=>'{}'],
    ['mode'=>0100600,'data'=>json_encode(['candidateId'=>'1','captions'=>$cues,'captionsRevision'=>1])]] as $corrupt) {
    $unsafe = $captionNodes; $unsafe[$jobPath.'/candidate-captions/2.json'] = $corrupt;
    [$out,,$unsafeState] = $runLifecycle($unsafe);
    check($unsafeState['currentJob']['candidates'] === [],'unsafe correction is never exposed');
    [$out] = $runLifecycle($unsafe,array_merge($captionPost,['captionsRevision'=>'1']));
    check(str_contains($out,'|STATUS=409'),'unsafe correction cannot be overwritten through save');
}
$cloneCaptionNodes = $captionNodes;
$cloneCaptionNodes[$jobPath.'/candidate-captions/2.json']['data'] = json_encode([
    'candidateId'=>'2', 'captions'=>$cues, 'captionsRevision'=>0]);
[$out,,$cloneRestored] = $runLifecycle($cloneCaptionNodes);
check(count($cloneRestored['currentJob']['candidates']) === 3
    && $cloneRestored['currentJob']['candidates'][1]['captionsRevision'] === 0,
    'cache-only reedit revision zero preserves all three visible candidates');
[$out,,$cloneSaved] = $runLifecycle($cloneCaptionNodes, $captionPost);
check($cloneSaved['captionsRevision'] === 1, 'revision-zero cloned captions remain editable');
foreach ([-1, null, 'invalid'] as $badRevision) {
    $invalidClone = $cloneCaptionNodes;
    $invalidClone[$jobPath.'/candidate-captions/2.json']['data'] = json_encode([
        'candidateId'=>'2','captions'=>$cues,'captionsRevision'=>$badRevision]);
    [$out,,$invalidCloneState] = $runLifecycle($invalidClone);
    check($invalidCloneState['currentJob']['candidates'] === [], 'invalid clone caption revision rejected');
}
[$out,,$restoredCaptions] = $runLifecycle($captionNodes);
check($restoredCaptions['currentJob']['candidates'][1]['captions'] == $cues
    && $restoredCaptions['currentJob']['candidates'][1]['captionsRevision'] === 1,'GET restores saved caption correction');
$previewPost = array_merge($selection,['action'=>'bodyPreview','id'=>$jobId,'csrf'=>'abc','captionsRevision'=>'1','speed'=>'1.8',
    'candidateOverrides'=>json_encode([['id'=>'2','captions'=>[['start'=>0,'end'=>1,'text'=>'untrusted override']],'captionsRevision'=>1]])]);
[$out] = $runLifecycle($captionNodes,array_merge($previewPost,['captionsRevision'=>'0']));
check(str_contains($out,'|STATUS=409'),'stale preview revision rejected');
[$out,$renderNodes,$preview] = $runLifecycle($captionNodes,$previewPost);
check(str_contains($out,'|STATUS=202'),'1.8x corrected body request accepted');
$correctedDir = $jobPath.'/body-previews/'.$preview['revision'];
$correctedRequest = json_decode($renderNodes[$correctedDir.'/request.json']['data'],true);
check($correctedRequest['candidateOverrides'] === [['id'=>'2','captions'=>$savedCaptions['captions'],'captionsRevision'=>1]],'server freezes selected caption override');
$renderNodes[$correctedDir.'/status.json'] = ['mode'=>0100600,'data'=>json_encode(['revision'=>$preview['revision'],'status'=>'completed'])];
$renderNodes[$correctedDir.'/preview.mp4'] = ['mode'=>0100600,'data'=>'MP4'];
$finalPost = array_merge($previewPost,['action'=>'finalize','bodyPreviewRevision'=>$preview['revision']]);
[$out] = $runLifecycle($renderNodes,array_merge($finalPost,['captionsRevision'=>'0']));
check(str_contains($out,'|STATUS=409'),'stale final caption revision rejected');
[$out,$newCaptionNodes] = $runLifecycle($renderNodes,array_merge($captionPost,['captionsRevision'=>'1','captions'=>'[]']));
check(str_contains($out,'|STATUS=200'),'empty correction explicitly clears captions');
[$out] = $runLifecycle($newCaptionNodes,array_merge($finalPost,['captionsRevision'=>'2']));
check(str_contains($out,'|STATUS=409'),'completed preview from older captions cannot finalize');
[$out,$finalCaptionNodes] = $runLifecycle($renderNodes,$finalPost);
check(str_contains($out,'|STATUS=202'),'matching correction and completed body finalize');
$finalCaptionSelection = json_decode($finalCaptionNodes[$jobPath.'/selection.json']['data'],true);
check($finalCaptionSelection['candidateOverrides'] === $correctedRequest['candidateOverrides'],'final snapshot preserves exact reviewed captions');
[$out,$blockedSave] = $runLifecycle($finalCaptionNodes,array_merge($captionPost,['captionsRevision'=>'1']));
check(str_contains($out,'|STATUS=409') && $blockedSave[$jobPath.'/candidate-captions/2.json'] === $finalCaptionNodes[$jobPath.'/candidate-captions/2.json'],'finalization locks caption mutation');
foreach (['1','1.1','1.2','1.3','1.4','1.5','1.6','1.7','1.8','0.9','1.85','1.9',''] as $speed) {
    [$out] = $runLifecycle($queueNodes,array_merge($selection,['action'=>'bodyPreview','id'=>$jobId,'csrf'=>'abc','speed'=>$speed]));
    check(str_contains($out,'|STATUS='.(shorts_speed($speed) === null ? 422 : 202)),'body endpoint speed validation '.$speed);
    $speedNodes = $queueNodes;
    $speedRequest = json_decode($speedNodes[$previewDir.'/request.json']['data'],true); $speedRequest['speed'] = $speed;
    $speedNodes[$previewDir.'/request.json']['data'] = json_encode($speedRequest);
    [$out] = $runLifecycle($speedNodes,array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc','speed'=>$speed]));
    check(str_contains($out,'|STATUS='.(shorts_speed($speed) === null ? 422 : 202)),'final endpoint speed validation '.$speed);
}
foreach (['평안한 말씀'=>'평안한 말씀', ''=>'', "첫째\n둘째"=>"첫째\n둘째", "첫째\r\n\r\n둘째"=>"첫째\n\n둘째"] as $title=>$expected) {
    [$out, $titleSaved] = $runLifecycle($queueNodes, array_merge($fields,['action'=>'saveDraft','csrf'=>'abc','title'=>$title]));
    check(str_contains($out,'|STATUS=200'), 'multiline title actual draft save');
    [$out, , $titleReloaded] = $runLifecycle($titleSaved);
    check($titleReloaded['draft']['title'] === $expected, 'multiline title actual draft reload');
    [$out, $titleFinalized] = $runLifecycle($titleSaved, array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']));
    $titleDesign = json_decode($titleFinalized[$jobPath.'/selection.json']['data'] ?? '{}',true)['design'] ?? [];
    check(str_contains($out,'|STATUS=202') && ($titleDesign['title'] ?? null) === $expected, 'multiline title immutable final design');
}
foreach ([['제목만',''], ['', '본문\n\n문단 유지']] as [$heading,$body]) {
    $pair = array_merge($fields, ['action'=>'saveDraft','csrf'=>'abc','endingTexts'=>json_encode([$body,'']),
        'endingTitles'=>json_encode([$heading,''])]);
    [$out, $endingPairSaved] = $runLifecycle($queueNodes, $pair);
    check(str_contains($out,'|STATUS=200'), 'explicit title/body native save');
    [$out, $endingPairFinal] = $runLifecycle($endingPairSaved, array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']));
    $endingPairDesign = json_decode($endingPairFinal[$jobPath.'/selection.json']['data'] ?? '{}',true)['design'] ?? [];
    check(str_contains($out,'|STATUS=202') && $endingPairDesign['endingTitles'] === [$heading,'']
        && $endingPairDesign['endingTexts'] === [$body,''], 'final snapshot preserves raw aligned title/body values');
}
$endingFixture = $queueNodes;
$endingSnapshot = $draftFixture;
$endingSnapshot['endingEnabled'] = false;
$endingFixture[$draftPath . '/draft.json']['data'] = json_encode($endingSnapshot);
[$out, $endingFinalized] = $runLifecycle($endingFixture, array_merge($selection, ['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']));
$endingDesign = json_decode($endingFinalized[$jobPath . '/selection.json']['data'] ?? '{}', true)['design'] ?? [];
[$out, $fontSaved] = $runLifecycle($queueNodes, array_merge($fields,
    ['action'=>'saveDraft','csrf'=>'abc','bodyTitleFontSize'=>'82','bodyCaptionFontSize'=>'96']));
check(str_contains($out,'|STATUS=200'), 'body font draft save succeeds');
[$out, , $fontReloaded] = $runLifecycle($fontSaved);
$fontDraft = $fontReloaded['draft'];
check($fontDraft['bodyTitleFontSize'] === 82 && $fontDraft['bodyCaptionFontSize'] === 96,
    'body fonts persist through native draft endpoint');
[$out, $fontFinalized] = $runLifecycle($fontSaved, array_merge($selection,['action'=>'finalize','id'=>$jobId,'csrf'=>'abc']));
$fontDesign = json_decode($fontFinalized[$jobPath.'/selection.json']['data'] ?? '{}',true)['design'] ?? [];
check(str_contains($out,'|STATUS=202') && $fontDesign['bodyTitleFontSize'] === 82 && $fontDesign['bodyCaptionFontSize'] === 96,
    'body fonts freeze into final renderer design contract');
check(str_contains($out, '|STATUS=202') && ($endingDesign['endingEnabled'] ?? null) === false
    && $endingDesign['endingTexts'] === $draftFixture['endingTexts'], 'disabled endings preserved in final selection design');
[$out, $endingSaved] = $runLifecycle($queueNodes, array_merge($fields, ['action'=>'saveDraft','csrf'=>'abc','endingEnabled'=>'false']));
check(json_decode($endingSaved[$migratedDraftPath . '/draft.json']['data'], true)['endingEnabled'] === false, 'ending flag draft round trip');
$completed = $queueNodes;
$completed[$jobPath . '/status.json']['data'] = json_encode(['status'=>'completed', 'completedAt'=>gmdate('Y-m-d\TH:i:s\Z')]);
$post = ['action'=>'dismiss', 'id'=>$jobId, 'csrf'=>'abc'];
[$out, $hidden, $response] = $runLifecycle($completed, $post);
check(str_contains($out, '|STATUS=200') && isset($hidden[$jobPath . '/dismissed.json']), 'manual dismissal marker');
foreach (['request.json', 'status.json', 'preview-1.mp4'] as $file) check($hidden[$jobPath . '/' . $file] === $completed[$jobPath . '/' . $file], 'dismiss preserves ' . $file);
[$out, , $response] = $runLifecycle($hidden);
check($response['items'] === [] && $response['currentJob']['status'] === 'completed', 'hidden job still polls in wizard');
foreach (['queued','analyzing','awaiting_selection','rendering','failed'] as $status) {
    $nodes = $hidden;
    $nodes[$jobPath . '/status.json']['data'] = json_encode(['status'=>$status, 'completedAt'=>'2000-01-01T00:00:00Z']);
    [$out, , $response] = $runLifecycle($nodes);
    check(count($response['items']) === 1, 'noncompleted never hidden ' . $status);
    [$out] = $runLifecycle($nodes, $post);
    check(str_contains($out, '|STATUS=409'), 'noncompleted dismiss rejected ' . $status);
}
foreach (['dismiss','retry'] as $action) {
    foreach ([[false,'full',['csrf'=>'abc'],401], [true,'full',[],403], [true,'shorts',['csrf'=>'abc'],$action === 'dismiss' ? 200 : 409],
        [true,'full',['csrf'=>'wrong'],403], [true,'full',['csrf'=>'abc','id'=>'../bad'],404],
        [true,'full',['csrf'=>'abc','id'=>[]],404], [true,'full',['csrf'=>'abc','id'=>null],404]] as [$login,$role,$values,$status]) {
        [$out] = $runLifecycle($completed, array_merge(['action'=>$action,'id'=>$jobId], $values), $login, $role);
        check(str_contains($out, '|STATUS=' . $status), 'lifecycle auth/input ' . $action . ' ' . $status);
    }
}
foreach ([[['completedAt'=>'2000-01-01T00:00:00Z'],0], [['updatedAt'=>'2000-01-01T00:00:00Z'],0],
    [['completedAt'=>'invalid','updatedAt'=>'2000-01-01T00:00:00Z'],1], [['completedAt'=>null],1], [[],1],
    [['completedAt'=>'2099-01-01T00:00:00Z'],1]] as [$timestamps,$countVisible]) {
    $nodes = $completed;
    $nodes[$jobPath . '/status.json']['data'] = json_encode(['status'=>'completed'] + $timestamps);
    [$out, , $response] = $runLifecycle($nodes);
    check(count($response['items']) === $countVisible, 'completion timestamp visibility');
}
$boundaryNodes = $completed;
$boundaryNodes[$jobPath . '/status.json']['data'] = '{"status":"completed","completedAt":"2026-01-01T00:00:00Z"}';
$boundaryCode = $sources['admin-auth.php'] . substr($sources['shorts-settings-lib.php'],5) . substr($sources['shorts-lib.php'],5)
    . substr($queueLibrary,5) . substr($sources['_memory_fs.php'],5)
    . 'AdminMemoryFiles::$nodes=' . var_export($boundaryNodes,true) . ';'
    . 'foreach ([86399,86400,86401] as $age) echo shorts_queue_visible(' . var_export($jobPath,true)
    . ',["status"=>"completed"],strtotime("2026-01-01T00:00:00Z")+$age)?"1":"0";';
[$exit,$out,$err] = subprocess($boundaryCode);
check($exit===0 && $err==='' && $out==='100', 'completion age exact 86400 boundary');
$failed = $queueNodes;
$failed[$jobPath . '/request.json']['data'] = json_encode(array_merge($fields, ['id'=>$jobId,'owner'=>$owner,'phase'=>'analyze']));
$failed[$jobPath . '/source'] = ['mode'=>0100600,'data'=>'ORIGINAL-FAILED-SOURCE'];
$failed[$jobPath . '/status.json']['data'] = json_encode(['status'=>'failed','error'=>'failure details']);
$failed[$jobPath . '/selection.json'] = ['mode'=>0100600,'data'=>json_encode(array_merge($selection, ['design'=>array_merge($fields, ['title'=>'final design','endingEnabled'=>false])]))];
$retryPost = ['action'=>'retry','id'=>$jobId,'csrf'=>'abc'];
[$out, $retried] = $runLifecycle($failed, $retryPost);
check(str_contains($out, '|STATUS=202') && !isset($retried[$jobPath . '/retry.json']),
    'legacy retry compatibility uses source-only download without a paid-analysis bypass');

}

// Explicit final rendering needs no intermediate body file, and freezes saved authority.
[$out, $directNodes, $directListing] = $runLifecycle($captionNodes);
$directDraft = $directListing['draft'];
$directPath = $draftPath . '/projects/' . $directDraft['projectId'] . '/draft.json';
$directDraft['selection'] = shorts_selection(array_merge($selection, ['captionsRevision'=>1,'speed'=>1.3]), $music);
unset($directDraft['selection']['bodyPreviewRevision']);
$directDraft['autoUploadYoutube'] = true;
$directNodes[$directPath]['data'] = json_encode($directDraft);
foreach (array_keys($directNodes) as $path) if (str_contains($path,'/body-previews')) unset($directNodes[$path]);
$directPost = array_merge($selection, ['action'=>'finalizeDirect','csrf'=>'abc','id'=>$jobId,
    'projectId'=>$directDraft['projectId'],'projectRevision'=>(string)$directDraft['projectRevision'],
    'captionsRevision'=>'1','speed'=>'1.8','candidateOverrides'=>'[{"id":"2","captions":[]}]']);
unset($directPost['bodyPreviewRevision']);
[$out, $directFinal] = $runLifecycle($directNodes, $directPost);
check(str_contains($out,'|STATUS=202'), 'explicit direct final accepted without body render '.$out);
$immutable = json_decode($directFinal[$jobPath.'/selection.json']['data'] ?? '{}', true);
check(!isset($immutable['bodyPreviewRevision']) && $immutable['speed'] === 1.3, 'direct final uses saved settings without fake revision');
check($immutable['candidateOverrides'][0]['captions'] === $cues && $immutable['captionsRevision'] === 1, 'direct final snapshots authoritative corrected captions');
check($immutable['autoUploadYoutube'] === true && $immutable['design']['title'] === $directDraft['title'], 'direct final snapshots boolean upload choice and design');
foreach ([['csrf'=>'wrong', 'expected'=>403], ['projectRevision'=>'-1','expected'=>409],
    ['projectId'=>null,'expected'=>404], ['captionsRevision'=>'0','expected'=>409],
    ['bodyPreviewRevision'=>str_repeat('f',32),'expected'=>409], ['action'=>'finalize','expected'=>409]] as $invalid) {
    $expected = $invalid['expected']; unset($invalid['expected']);
    [$out, $unchanged] = $runLifecycle($directNodes, array_merge($directPost,$invalid));
    check(str_contains($out,'|STATUS='.$expected) && !isset($unchanged[$jobPath.'/selection.json']), 'direct final guards invalid/missing/stale inputs '.$expected);
}

eval(substr($sources['_production_native.php'], 5));
eval(substr($sources['_projects_native.php'], 5));
eval(substr($sources['_ai_design_native.php'], 5));
eval(substr($sources['_preparation_native.php'], 5));
eval(substr($sources['_telegram_native.php'], 5));
eval(substr($sources['_music_maintenance_native.php'], 5));
eval(substr($sources['_source_analysis_native.php'], 5));
