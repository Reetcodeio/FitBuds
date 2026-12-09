Pod::Spec.new do |s|
  s.name = 'FitBudsDevice'
  s.version = '1.0.0'
  s.summary = 'FitBuds device health, speech and meal photos'
  s.author = 'FitBuds'
  s.homepage = 'https://example.com/fitbuds'
  s.license = { :type => 'Proprietary' }
  s.source = { :path => '.' }
  s.platform = :ios, '15.1'
  s.swift_version = '5.9'
  s.static_framework = true
  s.dependency 'ExpoModulesCore'
  s.frameworks = 'HealthKit', 'Vision', 'Speech', 'AVFoundation'
  s.source_files = '**/*.swift'
end
